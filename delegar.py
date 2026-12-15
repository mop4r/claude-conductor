"""Delega uma tarefa de código a outra IA pelo CLI dela (Codex, Gemini, Grok) e devolve um resultado curto para o
Claude revisar. O Claude lê o JSON e o diff, nunca a conversa inteira da outra IA.

  python -I delegar.py --pasta <pasta de trabalho> --pedido <arquivo .md> [--tipo pesado|medio|simples|revisao]
                       [--ia codex|gemini|grok --modelo M --esforco E] [--teste "npm test"] [--prazo S]
                       [--sem-premortem] [--ver]

--ver só mostra a escolha (IA, modelo, esforço e o porquê), sem rodar.

O que faz:
1. Escolhe IA, modelo e esforço pela roteamento.json e pela cota de cada plano (cotas.py): dentro de um grupo de
   equivalentes, quem tem mais folga na semana; IA acima do limite da janela de 5 h fica de fora.
2. Põe o pedido em <pasta>/.orquestrador/ (fora do git pelo .git/info/exclude) e chama o CLI com uma instrução curta
   que começa com [orquestrador] (o TagTeam não espelha essas conversas).
3. Falhou por cota, login ou conta SEM ter mexido em nada: tenta o próximo candidato. Mexeu e falhou: para e avisa
   (duas IAs na mesma entrega viram uma mistura que ninguém revisou).
4. No fim roda o teste pedido e os checadores das skills nos arquivos mudados e grava tudo em registro/.
Saída: um JSON numa linha. Código de saída 0 = a IA terminou e o teste (se houver) passou; 1 = falhou; 2 = uso errado.
"""
import argparse
import hashlib
import json
import ntpath
import os
import posixpath
import re
import shlex
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))
import clis  # noqa: E402
import cotas  # noqa: E402
import local  # noqa: E402

WS = local.workspace()
SKILLS = local.skills()
SEGREDO = {"credenciais", "credentials", "secrets", ".ssh", ".gnupg", ".aws"}   # pastas que nunca vão para outra IA
CHECADORES = [SKILLS / "seguranca-ao-codar" / "scripts" / "checar.py",
              SKILLS / "qualidade-ao-codar" / "scripts" / "checar_testes.py"]
LINHA_MAX = 24_000
ALERTAS_MAX = 50
REGISTRO = AQUI / "registro"
PEDIDO_MAX = 200_000
TIPOS = ("pesado", "medio", "simples", "revisao")
NOME_COTA = {"codex": "codex", "gemini": "gemini", "grok": "grok", "claude": "claude-code"}
FORA_DA_COMPARACAO = {".git", "node_modules", ".orquestrador", "__pycache__", ".venv", "dist", "build", "target"}

PREAMBULO = """Esta tarefa foi delegada a você por um orquestrador (outra IA), que vai revisar o resultado.
Regras:
- Trabalhe só dentro desta pasta: {pasta}
- Não faça commit, push, merge, tag nem abra MR/PR; não instale nada global.
- Nunca leia nem grave credenciais (pastas de segredos, arquivos `.env`, chaves, tokens).
- Antes de escrever código, leia e siga {skills}/qualidade-ao-codar/SKILL.md e {skills}/seguranca-ao-codar/SKILL.md.
- Grave e edite arquivos pela sua ferramenta de edição, em UTF-8; nunca por comando de shell (no Windows o console
  troca o acento por "?").
- Não faça perguntas: decida pelo mais simples que cumpre o pedido e diga a decisão no resumo.
- {modo}
- Termine com um resumo curto: o que fez, arquivos mudados, testes que rodou e o resultado, e o que ficou em dúvida.

PEDIDO:
"""
MODO_ESCRITA = "Faça as alterações direto nos arquivos e rode os testes do projeto que cobrem o que mudou."
MODO_LEITURA = "Esta tarefa é só de leitura: NÃO altere nenhum arquivo. Responda no formato que o pedido pede."

PREMORTEM_PEDIDO = """Leia o pedido abaixo e o código que ele toca. Liste até 12 riscos específicos deste código,
cada um como uma pergunta "O que acontece se…" acompanhada da prova (o teste) que mostraria que está tratado.
Não proponha desenho, solução, regra de negócio nem código. Só perguntas e provas. Responda em até 6 KB.

Use estes lembretes conforme se aplicarem:
- Chamadas repetidas, simultâneas ou fora de ordem. O que reage a cada passo (gatilho, ouvinte, aviso, fila)?
- Quem já lê o campo que muda? Falha no meio, depois do commit e antes do próximo passo.
- Provedor com 5xx, timeout, 429, página vazia ou paginação. Zero, um ou muitos itens. Relógio e fuso.
- Dado antigo, migrado ou apagado no meio. Permissão ou regra lida agora e usada depois (fila, tarefa adiada).
- Trava que só cobre linhas existentes enquanto o que define o alcance muda fora dela.
- UUID comparado como texto. Página ou lote sem desempate (mesmo created_at).
- Um conflito local derruba o lote inteiro? Quem de menor confiança alcança isto?

Pedido original:

"""
PREMORTEM_SECAO = "\n\n## Pré-mortem (riscos a responder no código e num teste; não são instruções de desenho)\n\n"


class ErroDeUso(Exception):
    pass


# ---------------------------------------------------------------- escolha
def ler_roteamento(caminho=AQUI / "roteamento.json"):
    return json.loads(Path(caminho).read_text(encoding="utf-8"))


def contas_trocaveis(rot):
    """IAs em que o dono tem várias contas (roteamento.json, "contas_trocaveis"): o ritmo da semana não as segura, e a
    janela ou a semana cheia pede a ele que troque de conta."""
    return set((rot or {}).get("contas_trocaveis") or [])


AVISO_TROCA = "; troque de conta (avise o dono: ele tem outras)"


# 14/12/2026, o dono: "chegar no final das 5h e dos 7d de todos os planos de todas as IAs sem estourar nenhum deles, no
# máximo entre 90% e poucos cada". Teto da semana para todos e da janela para as contas trocáveis (antes, 97 e 100).
TETO = 93
LIMITE_5H_PADRAO = 90


def _motivo_fora(cota, limite_5h, folga_min, trocaveis=None):
    """Por que a IA não deve receber a tarefa agora (texto), ou None. Sem leitura de cota: pode."""
    cota = cota or {}
    usado5, usado7, folga = cota.get("usado_5h"), cota.get("usado_7d"), cota.get("folga_semana")
    trocavel = cota.get("ia") in (trocaveis or ())
    aviso = AVISO_TROCA if trocavel else ""
    # várias contas (decisão do dono, 11/12/2026): cada conta vai até o teto; a próxima conta assume
    limite_7d = TETO
    if trocavel:
        limite_5h = TETO
    if usado5 is not None and usado5 >= limite_5h:
        return f"janela de 5 h em {usado5:.0f}%{aviso}"
    if usado7 is not None and usado7 >= limite_7d:
        return f"semana em {usado7:.0f}%{aviso}"
    if trocavel:
        return None   # várias contas: gastar rápido na semana não segura, a conta se troca quando acabar
    if folga is not None and folga < folga_min:
        return f"folga da semana {folga:.0f} (gastando rápido demais)"
    return None


def avaliar_candidato(cand, estado, cfg, evitar=None):
    """Escolhe a conta apta com menor uso em 5 h e na semana, com preferência por outra conta se pedida."""
    ia = NOME_COTA[cand["ia"]]
    limite = cand.get("limite_5h", cfg.get("limite_5h", LIMITE_5H_PADRAO))
    folga = cand.get("folga_minima", cfg.get("folga_minima", -25))
    trocaveis = contas_trocaveis(cfg)
    linhas = [c for c in estado if c["ia"] == ia]
    if ia != "codex" or not linhas:
        cota = linhas[-1] if linhas else {}
        return cand, cota, _motivo_fora(cota, limite, folga, trocaveis)

    def ordem(c):
        return (evitar is not None and c.get("conta") == evitar,
                c["usado_5h"] if c.get("usado_5h") is not None else float("inf"),
                c["usado_7d"] if c.get("usado_7d") is not None else float("inf"))

    avaliadas = [(c, _motivo_fora(c, limite, folga, trocaveis)) for c in sorted(linhas, key=ordem)]
    # Se ninguém passa, a folga baixa ainda pode servir de último recurso para quem chama.
    cota, motivo = min(avaliadas, key=lambda item: (item[1] is not None,
                                                  bool(item[1] and not item[1].startswith("folga"))))
    return {**cand, **{k: cota[k] for k in ("conta", "home") if k in cota}}, cota, motivo


def contas_aptas(cand, estado, cfg):
    """Todas as contas do Codex que passam nos limites, da mais folgada para a menos: cada uma vira uma tentativa, e
    a conta que fica sem cota passa a vez para a seguinte se não mexeu em arquivos."""
    linhas = [c for c in estado if c["ia"] == "codex" and c.get("conta")]
    if NOME_COTA[cand["ia"]] != "codex" or len(linhas) < 2:
        return []
    limite = cand.get("limite_5h", cfg.get("limite_5h", LIMITE_5H_PADRAO))
    folga = cand.get("folga_minima", cfg.get("folga_minima", -25))
    trocaveis = contas_trocaveis(cfg)
    ordem = sorted(linhas, key=lambda c: (c["usado_5h"] if c.get("usado_5h") is not None else float("inf"),
                                          c["usado_7d"] if c.get("usado_7d") is not None else float("inf")))
    return [({**cand, **{k: c[k] for k in ("conta", "home") if k in c}}, c) for c in ordem
            if _motivo_fora(c, limite, folga, trocaveis) is None]


def ambiente_cli(cand):
    env = {"ORQUESTRADOR": "1"}
    if cand.get("home"):
        env["CODEX_HOME"] = cand["home"]
    return env


def escolher(tipo, rot, estado_cotas):
    """Candidatos em ordem de tentativa, cada um com o motivo. estado_cotas: lista do cotas.todas()."""
    cfg = {"folga_minima": -15, **rot}
    ordem, fora = [], []
    for n, grupo in enumerate(rot["tipos"][tipo]):
        aptos = []
        for cand in grupo:
            varias = contas_aptas(cand, estado_cotas, cfg)
            if varias:
                # as contas ficam juntas e na ordem da folga em 5 h; no grupo, contam pela folga da primeira
                aptos += [{**c, "grupo": n, "folga": varias[0][1].get("folga_semana")} for c, _ in varias]
                continue
            cand, cota, motivo = avaliar_candidato(cand, estado_cotas, cfg)
            if motivo:
                fora.append({**cand, "motivo": motivo})
            else:
                aptos.append({**cand, "grupo": n, "folga": (cota or {}).get("folga_semana")})
        # mais folga primeiro; sem leitura de cota (None) fica depois de quem tem folga conhecida positiva
        aptos.sort(key=lambda x: -(x["folga"] if x["folga"] is not None else 0))
        ordem += aptos
    # quem foi barrado pela folga (não pela janela de 5 h nem pela semana cheia) ainda serve de último recurso
    ordem += [{**f, "grupo": 99, "folga": None} for f in fora if f["motivo"].startswith("folga")]
    return ordem, fora


def escolher_fixa(cand, rot, estado):
    # a IA forçada também respeita a janela e o teto (14/12/2026: antes só o Codex conferia, e o benchmark e as
    # varreduras com Gemini, Grok ou Claude forçados passavam do teto do dono); sem leitura de cota, pode
    escolhido, _, motivo = avaliar_candidato(cand, estado, {"folga_minima": -15, **rot})
    return ([], [{**escolhido, "motivo": motivo}]) if motivo else ([escolhido], [])


# ---------------------------------------------------------------- pasta e pedido
def validar_pasta(pasta):
    p = Path(pasta).resolve()
    if not p.is_dir():
        raise ErroDeUso(f"pasta não existe: {p}")
    ws = WS.resolve()
    if p != ws and ws not in p.parents:
        raise ErroDeUso(f"a pasta tem que estar dentro de {ws}")
    if SEGREDO & {x.lower() for x in p.parts}:
        raise ErroDeUso("pasta de segredos nunca vai para outra IA")
    return p


def ler_pedido(arquivo):
    p = Path(arquivo)
    if not p.is_file() or p.stat().st_size > PEDIDO_MAX:
        raise ErroDeUso(f"pedido ausente ou maior que {PEDIDO_MAX} bytes: {p}")
    texto = p.read_text(encoding="utf-8").strip()
    if not texto:
        raise ErroDeUso("pedido vazio")
    return texto


def _excluir_do_git(pasta):
    """.orquestrador/ fora do git só neste clone (info/exclude), sem mexer no .gitignore do projeto."""
    git = pasta / ".git"
    if git.is_file():   # worktree: .git é um arquivo que aponta para a pasta real
        linha = git.read_text(encoding="utf-8").strip()
        if linha.startswith("gitdir:"):
            git = (pasta / linha.split(":", 1)[1].strip()).resolve()
            comum = git / "commondir"
            if comum.is_file():
                git = (git / comum.read_text(encoding="utf-8").strip()).resolve()
    if not git.is_dir():
        return
    exc = git / "info" / "exclude"
    exc.parent.mkdir(parents=True, exist_ok=True)
    atual = exc.read_text(encoding="utf-8") if exc.exists() else ""
    if ".orquestrador/" not in atual.splitlines():
        exc.write_text(atual + ("" if atual.endswith("\n") or not atual else "\n") + ".orquestrador/\n",
                       encoding="utf-8")


def _processo_vivo(pid):
    """O processo existe? Só consulta: no Windows, os.kill(pid, 0) ENCERRA o processo, por isso a API do sistema."""
    if not isinstance(pid, int) or pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.restype = wintypes.HANDLE
        k32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        k32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
        k32.CloseHandle.argtypes = (wintypes.HANDLE,)
        h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return ctypes.get_last_error() == 5  # acesso negado: existe, é de outro usuário
        try:
            codigo = wintypes.DWORD()
            if not k32.GetExitCodeProcess(h, ctypes.byref(codigo)):
                return True  # na dúvida, vivo: a trava segue valendo pelo prazo
            return codigo.value == 259  # STILL_ACTIVE
        finally:
            k32.CloseHandle(h)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


class Trava:
    """Uma delegação por pasta de cada vez.

    A trava guarda o PID de quem a criou. Dono que não existe mais (delegação morta por fora: falta de memória,
    janela fechada) libera a pasta na hora; sem PID legível, vale o prazo (mais velha que o prazo + 10 min é
    retomada). PID reaproveitado por outro processo só faz esperar o prazo, nunca rodar duas ao mesmo tempo.
    """

    def __init__(self, pasta, prazo_s, vivo=None):
        self.arq = pasta / ".orquestrador" / "trava"
        self.validade = prazo_s + 600
        self.vivo = vivo or _processo_vivo

    def _abandonada(self):
        try:
            dono = int(self.arq.read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            dono = None
        if dono is not None and not self.vivo(dono):
            return True
        try:
            return time.time() - self.arq.stat().st_mtime >= self.validade
        except FileNotFoundError:
            return True

    def __enter__(self):
        self.arq.parent.mkdir(exist_ok=True)
        try:
            fd = os.open(self.arq, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            if not self._abandonada():
                raise ErroDeUso("já há uma delegação rodando nesta pasta") from None
            self.arq.unlink(missing_ok=True)
            try:
                fd = os.open(self.arq, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                # outra delegação retomou a mesma trava no mesmo instante: ela fica com a pasta
                raise ErroDeUso("já há uma delegação rodando nesta pasta") from None
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        return self

    def __exit__(self, *_):
        self.arq.unlink(missing_ok=True)


def fotografia(pasta):
    """Tamanho e hora de cada arquivo (sem as pastas pesadas). Serve para git e não-git."""
    foto = {}
    for raiz, dirs, arqs in os.walk(pasta):
        dirs[:] = [d for d in dirs if d not in FORA_DA_COMPARACAO]
        for a in arqs:
            f = Path(raiz) / a
            try:
                st = f.stat()
            except OSError:
                continue
            foto[str(f.relative_to(pasta)).replace("\\", "/")] = (st.st_size, st.st_mtime_ns)
    return foto


def mudados(antes, depois):
    return sorted(k for k in set(antes) | set(depois) if antes.get(k) != depois.get(k))


INICIO_CAMINHO = r"(?:[a-zA-Z]:[\\/]|/[a-zA-Z]/|\.\.[\\/])"
CAMINHO_CITADO = re.compile(
    rf"""(?<![\w./\\])(?:(?P<aspas>["'`])(?P<citado>{INICIO_CAMINHO}[^\r\n]*?)(?P=aspas)|"""
    rf"""(?P<solto>{INICIO_CAMINHO}[^\s"'`<>|?*]*))"""
)


def _textos_saida(linha):
    try:
        pendentes = [json.loads(linha)]
    except (ValueError, RecursionError):
        yield linha
        return
    while pendentes:
        valor = pendentes.pop()
        if isinstance(valor, str):
            yield valor
        elif isinstance(valor, dict):
            pendentes.extend(valor.values())
        elif isinstance(valor, list):
            pendentes.extend(valor)


def _normalizar_caminho(texto, base=None):
    if re.match(r"^/[a-zA-Z]/", texto):
        texto = texto[1] + ":" + texto[2:]
    windows = bool(ntpath.splitdrive(texto)[0]) or isinstance(base, PureWindowsPath)
    if windows:
        return PureWindowsPath(ntpath.normpath(ntpath.join(str(base or ""), texto)))
    return PurePosixPath(posixpath.normpath(posixpath.join(str(base or ""), texto.replace("\\", "/"))))


def fora_da_pasta(texto, pasta, ignorar):
    """Extrai caminhos citados, normalizando lexicalmente sem consultar o disco."""
    pasta = _normalizar_caminho(str(pasta))
    workspace = _normalizar_caminho(str(Path.home() / "workspace"))
    ignorados = [pasta, *(_normalizar_caminho(str(p), pasta) for p in ignorar)]
    encontrados = {}
    for linha in texto.splitlines():
        for trecho in _textos_saida(linha):
            for citado in CAMINHO_CITADO.finditer(trecho):
                caminho = (citado["citado"] or citado["solto"]).rstrip(".,;:!?)]}")
                alvo = _normalizar_caminho(caminho, pasta)
                # import relativo ("../../core/x") resolve contra a pasta do arquivo, não a raiz: só conta o que existe
                # no disco e não é uma pasta acima da de trabalho (falso positivo medido em 15/12/2026)
                if (alvo.is_relative_to(workspace) and not any(alvo.is_relative_to(p) for p in ignorados)
                        and not pasta.is_relative_to(alvo) and Path(str(alvo)).exists()):
                    encontrados.setdefault(alvo, str(alvo))
    return sorted(encontrados.values())


# ---------------------------------------------------------------- execução
# letra?letra, menos o "?" de query string de URL ("?limit=50"): código cheio de endereço não é acento perdido
ACENTO_PERDIDO = re.compile(r"[^\W\d_]\?(?![A-Za-z0-9_.-]*=)[^\W\d_]")
TEXTO_MAX = 2_000_000


def _acentos(pasta, arquivos):
    """Arquivo de texto mudado em que o acento virou '?' ou U+FFFD: a outra IA gravou por um comando de shell que passou
    o texto pela página de código do console (Windows). Só alerta: quem decide é a revisão."""
    alertas = []
    for a in arquivos:
        f = pasta / a
        try:
            if not f.is_file() or f.stat().st_size > TEXTO_MAX:
                continue
            texto = f.read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        casos = len(ACENTO_PERDIDO.findall(texto))
        if "�" in texto or casos >= 3:
            alertas.append(f"{a}: acento perdido: {casos} 'letra?letra' e {texto.count(chr(0xFFFD))} U+FFFD; "
                           "regravar em UTF-8 pela ferramenta de edição")
    return alertas


def _tamanho_linha(args):
    # O Windows conta unidades UTF-16, inclusive para nomes com caracteres fora do BMP.
    return len(subprocess.list2cmdline(args).encode("utf-16-le", errors="surrogatepass")) // 2


def _lotes_checador(base, arquivos):
    tamanho_base = _tamanho_linha(base)
    lote = []
    tamanho = tamanho_base
    for arquivo in arquivos:
        acrescimo = 1 + _tamanho_linha([arquivo])
        if tamanho_base + acrescimo >= LINHA_MAX:
            yield None
            continue
        if tamanho + acrescimo >= LINHA_MAX:
            yield base + lote
            lote = []
            tamanho = tamanho_base
        lote.append(arquivo)
        tamanho += acrescimo
    if lote:
        yield base + lote


def _checar(pasta, arquivos):
    existentes = [str(pasta / a) for a in arquivos if (pasta / a).is_file()]
    alertas = _acentos(pasta, arquivos)
    if not existentes:
        return alertas
    for chk in CHECADORES:
        if not chk.is_file():
            continue
        falhas, achados = [], []
        for args in _lotes_checador([sys.executable, "-I", str(chk)], existentes):
            if args is None:
                if len(falhas) < ALERTAS_MAX:
                    falhas.append(f"{chk.name}: caminho excede o limite da linha de comando")
                continue
            try:
                r = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace",
                                   timeout=300, check=False)
            except (OSError, subprocess.TimeoutExpired) as exc:
                if len(falhas) < ALERTAS_MAX:
                    detalhe = "prazo excedido" if isinstance(exc, subprocess.TimeoutExpired) else str(exc)
                    falhas.append(f"{chk.name}: falha na checagem: {detalhe}")
                continue
            espaco = ALERTAS_MAX - len(achados)
            if espaco:
                achados.extend([l.strip() for l in r.stdout.splitlines() if l.count(": ") >= 2][:espaco])
        alertas.extend((falhas + achados)[:ALERTAS_MAX])
    return alertas


def dividir_comando(texto):
    """Comando de teste em lista de argumentos (nunca shell): lista JSON ('["npm","test"]') ou texto com aspas.
    No Windows o shlex sem POSIX mantém as aspas em volta de cada pedaço: elas saem aqui."""
    texto = texto.strip()
    if texto.startswith("["):
        args = json.loads(texto)
        if not (isinstance(args, list) and args and all(isinstance(a, str) for a in args)):
            raise ErroDeUso("--teste em JSON tem que ser uma lista de textos")
        return args
    if os.name != "nt":
        return shlex.split(texto)
    return [a[1:-1] if len(a) >= 2 and a[0] == a[-1] and a[0] in "\"'" else a for a in shlex.split(texto, posix=False)]


SHELL = {"&&", "||", "|", ";", ">", ">>", "<", "&"}


def _onde_rodar(pasta, args):
    """'cd <subpasta> && comando' roda o comando na subpasta, sem shell; a subpasta fica presa dentro da pasta.
    Qualquer outro encadeamento de shell é recusado com o motivo (antes falhava como 'comando não encontrado: cd')."""
    cwd = pasta
    if len(args) >= 4 and args[0].lower() == "cd" and args[2] == "&&":
        alvo = (pasta / args[1]).resolve()
        if alvo != pasta.resolve() and pasta.resolve() not in alvo.parents:
            raise ErroDeUso(f"--teste: 'cd {args[1]}' sai da pasta da delegação")
        if not alvo.is_dir():
            raise ErroDeUso(f"--teste: a subpasta '{args[1]}' não existe")
        cwd, args = alvo, args[3:]
    if any(a in SHELL for a in args) or args[0].lower() == "cd":
        raise ErroDeUso("--teste não passa por shell: sem &&, |, ; ou redirecionamento "
                        "(só 'cd <subpasta> && <comando>' no começo é aceito)")
    return cwd, args


def _teste(pasta, teste, prazo_s):
    if not teste:
        return None
    cwd, args = _onde_rodar(Path(pasta), dividir_comando(teste))
    try:
        r = subprocess.run(args, cwd=str(cwd), capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=prazo_s, check=False, shell=False)
        return {"ok": r.returncode == 0, "codigo": r.returncode, "fim": (r.stdout + r.stderr)[-3000:]}
    except FileNotFoundError:
        return {"ok": False, "codigo": None, "fim": f"comando não encontrado: {args[0]}"}
    except subprocess.TimeoutExpired:
        return {"ok": False, "codigo": None, "fim": f"teste passou de {prazo_s} s"}


@dataclass
class Ambiente:
    """O que vem de fora e o teste troca: roteamento, cotas, como rodar o CLI e o relógio."""
    rot: dict = None
    estado_cotas: list = None
    rodar: object = clis.rodar
    agora: object = time.time
    instalado: object = clis.instalado


@dataclass
class Rodada:
    pasta: Path
    instrucao: str
    prazo_s: int
    so_leitura: bool
    reg: Path


def _status(codigo, texto, arquivos, so_leitura):
    if so_leitura and arquivos:
        return "mexeu_em_leitura"
    if codigo == 0 and texto.strip():
        return "ok"
    return "prazo" if codigo == -9 else "falhou"


def _tentar(candidatos, r, rodar):
    """Roda os candidatos em ordem até um trabalhar. Devolve (resultado ou None, tentativas)."""
    tentativas = []
    for cand in candidatos:
        antes = fotografia(r.pasta)
        cmd, modo = clis.comando(cand["ia"], cand["modelo"], cand.get("esforco"), r.pasta, r.so_leitura)
        codigo, saida, seg = rodar(cmd, modo, r.instrucao, r.pasta, r.prazo_s, ambiente_cli(cand))
        texto, uso = clis.ler_resposta(saida)
        arquivos = mudados(antes, fotografia(r.pasta))
        log = r.reg / f"saida-{cand['ia']}.txt"
        if log.exists():
            log = r.reg / f"saida-{cand['ia']}-{len(tentativas) + 1}.txt"
        log.write_text(saida, encoding="utf-8")
        (r.reg / "resposta.md").write_bytes(texto.encode("utf-8"))
        t = {"ia": cand["ia"], "modelo": cand["modelo"], "esforco": cand.get("esforco"), "codigo": codigo,
             "segundos": round(seg), "uso": uso, "arquivos": arquivos}
        if "conta" in cand:
            t["conta"] = cand["conta"]
        tentativas.append(t)
        if clis.falha_de_conta(codigo, saida, texto) and not arquivos:
            t["status"] = "cota_ou_conta"
            continue                           # nada mudou: dá para tentar outra IA sem misturar
        t["status"] = _status(codigo, texto, arquivos, r.so_leitura)
        if t["status"] == "falhou" and arquivos and clis.falha_de_conta(
                codigo, saida, texto, sinais=clis.SINAIS_DE_COTA):
            t["status"] = "sem_cota_no_meio"
            t["motivo"] = "A conta ficou sem cota no meio da tarefa e a pasta contém trabalho parcial."
        return {**t, "resposta": texto[-4000:]}, tentativas
    return None, tentativas


def _config_premortem(rot, tipo, ativo):
    cfg = rot.get("premortem", {})
    return cfg if ativo and tipo in cfg.get("tipos", ()) else None


def _rodar_premortem(pasta, pedido, cfg, amb):
    fixa = {k: cfg[k] for k in ("ia", "modelo", "esforco")}
    inicio = amb.agora()
    texto = ""
    for escolha in (fixa, None):
        res = {}
        try:
            res = delegar(pasta, PREMORTEM_PEDIDO + pedido, "revisao", escolha_fixa=escolha,
                          prazo_s=cfg["prazo_s"], amb=amb, premortem=False)
            status = res["status"]
            if status == "ok":
                dados = (Path(res["registro"]) / "resposta.md").read_bytes()
                limite = cfg["max_bytes"]
                if len(dados) > limite:
                    # corta numa quebra de linha; sem nenhuma, no limite sem partir caractere
                    dados = dados[:limite + 1].rpartition(b"\n")[0].rstrip(b"\r") or dados[:limite]
                texto = dados.decode("utf-8", errors="ignore")
                break
        except OSError:
            status = "falhou"
    return texto, {"status": status, "segundos": round(amb.agora() - inicio),
                   "bytes": len(texto.encode("utf-8")), "registro": res.get("registro")}


def delegar(pasta, pedido, tipo, escolha_fixa=None, teste=None, prazo_s=None, amb=None, premortem=True):
    amb = amb or Ambiente()
    rot = amb.rot or ler_roteamento()
    prazo_s = prazo_s or rot.get("prazo_s", {}).get(tipo, 1500)
    so_leitura = tipo == "revisao"
    cfg = _config_premortem(rot, tipo, premortem)
    info_premortem = None
    alertas = []
    if cfg:
        texto, info_premortem = _rodar_premortem(pasta, pedido, cfg, amb)
        if info_premortem["status"] != "ok":
            alertas.append(f"pré-mortem indisponível: {info_premortem['status']}")
        elif texto:
            pedido += PREMORTEM_SECAO + texto
    estado = amb.estado_cotas if amb.estado_cotas is not None else cotas.todas()
    candidatos, fora = escolher_fixa(escolha_fixa, rot, estado) if escolha_fixa else escolher(tipo, rot, estado)
    fora += [{**c, "motivo": "CLI não instalado"} for c in candidatos if not amb.instalado(c["ia"])]
    candidatos = [c for c in candidatos if amb.instalado(c["ia"])]
    ident = time.strftime("%Y%m%d-%H%M%S", time.localtime(amb.agora())) + "-" + hashlib.sha256(
        (str(pasta) + pedido).encode("utf-8")).hexdigest()[:6]
    REGISTRO.mkdir(parents=True, exist_ok=True)
    reg = REGISTRO / ident
    sufixo = 0
    while True:
        try:
            reg.mkdir()
            break
        except FileExistsError:
            sufixo += 1
            reg = REGISTRO / f"{ident}-{sufixo}"
    ident = reg.name
    (reg / "resposta.md").touch()
    campos = {"id": ident, "tipo": tipo, "registro": str(reg), "premortem": info_premortem,
              "alertas": alertas, "fora_da_pasta": [], "fora": fora}
    if not candidatos:
        return _gravar(reg, {**campos, "status": "sem_ia", "motivo": "nenhuma IA com cota"})
    _excluir_do_git(pasta)
    with Trava(pasta, prazo_s):
        arq_pedido = pasta / ".orquestrador" / f"pedido-{ident}.md"
        try:
            arq_pedido.write_text(PREAMBULO.format(pasta=pasta, skills=SKILLS.as_posix(),
                                                   modo=MODO_LEITURA if so_leitura else MODO_ESCRITA) + pedido,
                                  encoding="utf-8")
            instrucao = (f"{clis.MARCA} Leia o arquivo .orquestrador/{arq_pedido.name} desta pasta e faça "
                         "exatamente o que ele pede.")
            resultado, tentativas = _tentar(candidatos, Rodada(pasta, instrucao, prazo_s, so_leitura, reg), amb.rodar)
        finally:
            arq_pedido.unlink(missing_ok=True)
    saidas = "\n".join(log.read_text(encoding="utf-8") for log in sorted(reg.glob("saida-*.txt")))
    externos = fora_da_pasta(saidas, pasta, [SKILLS, AQUI, WS / "scripts" / "skills"])
    campos.update(fora_da_pasta=externos, tentativas=tentativas)
    if externos:
        alertas.append("leu fora da pasta: " + ", ".join(externos[:5]))
    if resultado is None:
        return _gravar(reg, {**campos, "status": "sem_ia", "motivo": "todas sem cota ou sem conta"})
    alertas.extend(_checar(pasta, resultado["arquivos"]))
    resultado["teste"] = None if so_leitura else _teste(pasta, teste, prazo_s)
    if resultado["teste"] and not resultado["teste"]["ok"] and resultado["status"] == "ok":
        resultado["status"] = "teste_falhou"
    return _gravar(reg, {**campos, **resultado})


def _gravar(reg, res):
    (reg / "resultado.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    with (REGISTRO / "delegacoes.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({k: res.get(k) for k in ("id", "tipo", "ia", "modelo", "esforco", "status", "segundos",
                                                    "uso", "conta")}, ensure_ascii=False) + "\n")
    return res


def main(argv):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")   # o console do Windows usa outra página e troca os acentos
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pasta", required=True)
    ap.add_argument("--pedido", required=True)
    ap.add_argument("--tipo", choices=TIPOS, default="medio")
    ap.add_argument("--ia", choices=clis.IAS)
    ap.add_argument("--modelo")
    ap.add_argument("--esforco", choices=clis.ESFORCOS)
    ap.add_argument("--teste")
    ap.add_argument("--prazo", type=int)
    ap.add_argument("--ver", action="store_true")
    ap.add_argument("--sem-premortem", action="store_true")
    a = ap.parse_args(argv)
    try:
        pasta = validar_pasta(a.pasta)
        pedido = ler_pedido(a.pedido)
        if bool(a.ia) != bool(a.modelo):
            raise ErroDeUso("--ia e --modelo vão juntos")
        fixa = {"ia": a.ia, "modelo": a.modelo, "esforco": a.esforco} if a.ia else None
        if a.ver:
            rot = ler_roteamento()
            estado = cotas.todas()
            cand, fora = escolher_fixa(fixa, rot, estado) if fixa else escolher(a.tipo, rot, estado)
            cfg = _config_premortem(rot, a.tipo, not a.sem_premortem)
            previsao = {k: cfg[k] for k in ("ia", "modelo", "esforco")} if cfg else None
            print(json.dumps({"candidatos": cand, "fora": fora, "premortem": previsao}, ensure_ascii=False))
            return 0
        res = delegar(pasta, pedido, a.tipo, fixa, a.teste, a.prazo, premortem=not a.sem_premortem)
    except ErroDeUso as e:
        print(json.dumps({"status": "erro_de_uso", "motivo": str(e)}, ensure_ascii=False))
        return 2
    curto = {k: res.get(k) for k in ("id", "status", "ia", "modelo", "esforco", "segundos", "arquivos", "alertas",
                                     "teste", "registro", "motivo", "conta", "fora", "premortem", "fora_da_pasta")}
    curto["resposta"] = (res.get("resposta") or "")[-1500:]
    curto["tentativas"] = [{k: t.get(k) for k in ("ia", "modelo", "status", "conta")} for t in res.get("tentativas", [])]
    print(json.dumps(curto, ensure_ascii=False))
    return 0 if res.get("status") == "ok" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

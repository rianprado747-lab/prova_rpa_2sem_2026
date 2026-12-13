import csv
import logging
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
from typing import Any

if os.name != "nt":
    os.environ.pop("WAYLAND_DISPLAY", None)
    os.environ.pop("XDG_SESSION_TYPE", None)

from PIL import Image

from config import settings

TITULO_JANELA_ERP = "ERP Legado - Contas a Pagar"


def _imagem_toda_preta(img: Image.Image) -> bool:
    """Verifica se todos os pixels da imagem estão zerados (bug do XWayland/WSLg)."""
    extremos = img.convert("RGB").getextrema()
    return all(canal[1] == 0 for canal in extremos)


def _capturar_tela_x11_direto() -> Image.Image | None:
    """Fallback puro em Python para Docker/Xvfb: captura o root window via python-xlib."""
    try:
        from Xlib import X, display
    except ImportError:
        return None

    disp = None
    try:
        disp = display.Display()
        root = disp.screen().root
        geom = root.get_geometry()
        raw = root.get_image(0, 0, geom.width, geom.height, X.ZPixmap, 0xFFFFFFFF)
        dados = raw.data if isinstance(raw.data, bytes) else raw.data.encode("latin-1")
        if len(dados) != geom.width * geom.height * 4:
            return None
        return Image.frombytes("RGB", (geom.width, geom.height), dados, "raw", "BGRX")
    except Exception:
        return None
    finally:
        if disp is not None:
            try:
                disp.close()
            except Exception:
                pass


def _capturar_tela_wsl_windows(destino: Path) -> bool:
    """Fallback para WSL2/WSLg: captura a tela onde o WSLg exibe a janela Tkinter."""
    if "WSL_DISTRO_NAME" not in os.environ or not shutil.which("powershell.exe"):
        return False

    caminho_win = subprocess.check_output(
        ["wslpath", "-w", str(destino.resolve())], text=True
    ).strip()
    caminho_escapado = caminho_win.replace("'", "''")

    script_ps = (
        "Add-Type -AssemblyName System.Windows.Forms,System.Drawing; "
        "$b = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds; "
        "$bmp = New-Object System.Drawing.Bitmap($b.Width, $b.Height); "
        "$g = [System.Drawing.Graphics]::FromImage($bmp); "
        "$g.CopyFromScreen($b.Location, [System.Drawing.Point]::Empty, $b.Size); "
        f"$bmp.Save('{caminho_escapado}', [System.Drawing.Imaging.ImageFormat]::Png); "
        "$g.Dispose(); $bmp.Dispose()"
    )
    resultado = subprocess.run(
        ["powershell.exe", "-NoProfile", "-Command", script_ps],
        capture_output=True,
        text=True,
    )
    return resultado.returncode == 0 and destino.exists()


def _configurar_screenshot_linux(pyautogui_mod: Any, pyscreeze_mod: Any) -> None:
    """Configura captura de tela no Linux/Docker/WSLg com múltiplos fallbacks."""
    if os.name == "nt":
        return

    tem_scrot = bool(shutil.which("scrot"))

    def _capturar_para_arquivo(destino: Path) -> Image.Image:
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.unlink(missing_ok=True)
        img: Image.Image | None = None

        if tem_scrot:
            res = subprocess.run(["scrot", str(destino)], check=False)
            if res.returncode == 0 and destino.exists():
                with Image.open(destino) as raw:
                    img = raw.copy()

            if img is None or _imagem_toda_preta(img):
                destino.unlink(missing_ok=True)
                res_janela = subprocess.run(["scrot", "-u", str(destino)], check=False)
                if res_janela.returncode == 0 and destino.exists():
                    with Image.open(destino) as raw_janela:
                        img = raw_janela.copy()

        if img is None or _imagem_toda_preta(img):
            img_x11 = _capturar_tela_x11_direto()
            if img_x11 is not None and not _imagem_toda_preta(img_x11):
                img = img_x11
                img.save(destino)

        if (img is None or _imagem_toda_preta(img)) and _capturar_tela_wsl_windows(destino):
            with Image.open(destino) as raw_wsl:
                img = raw_wsl.copy()

        if img is None:
            raise RuntimeError(f"Não foi possível capturar a tela em '{destino}'.")

        return img

    def _screenshot_linux(
        imageFilename: str | None = None,
        region: tuple[int, int, int, int] | None = None,
    ) -> Image.Image:
        if imageFilename is not None:
            destino = Path(imageFilename)
            img = _capturar_para_arquivo(destino)
            if region is not None:
                left, top, width, height = region
                img = img.crop((left, top, left + width, top + height))
                img.save(destino)
            return img

        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
            caminho_tmp = Path(tmp.name)
        try:
            img = _capturar_para_arquivo(caminho_tmp)
            if region is not None:
                left, top, width, height = region
                img = img.crop((left, top, left + width, top + height))
            return img
        finally:
            caminho_tmp.unlink(missing_ok=True)

    pyscreeze_mod._screenshot_linux = _screenshot_linux
    pyautogui_mod.screenshot = _screenshot_linux


def _carregar_pyautogui() -> Any:
    """Importa PyAutoGUI sob demanda para evitar falha em ambientes sem $DISPLAY."""
    if os.name != "nt" and not os.environ.get("DISPLAY"):
        raise RuntimeError(
            f"Variável DISPLAY ausente e janela '{TITULO_JANELA_ERP}' não está aberta. "
            "No Linux/Docker, execute com servidor gráfico ativo (ex.: xvfb-run)."
        )

    try:
        import pyautogui
        import pyscreeze
    except Exception as erro:
        raise RuntimeError(
            f"Não foi possível inicializar o ambiente gráfico para '{TITULO_JANELA_ERP}': {erro}"
        ) from erro

    _configurar_screenshot_linux(pyautogui, pyscreeze)
    return pyautogui


def _formatar_cnpj_erp(cnpj: str) -> str:
    """Garante a máscara 00.000.000/0000-00 exigida pelo ERP Desktop."""
    digitos = re.sub(r"\D", "", cnpj)
    if len(digitos) != 14:
        raise ValueError(f"CNPJ inválido para lançamento no ERP Desktop: '{cnpj}'")
    return f"{digitos[:2]}.{digitos[2:5]}.{digitos[5:8]}/{digitos[8:12]}-{digitos[12:]}"


def _formatar_valor_erp(valor: str) -> str:
    """Converte valor monetário ('1250.00') para o formato do ERP ('1250,00')."""
    texto = str(valor).replace("R$", "").strip()
    if "," in texto and "." in texto:
        texto = texto.replace(".", "").replace(",", ".")
    elif "," in texto:
        texto = texto.replace(",", ".")
    numero = float(texto)
    return f"{numero:.2f}".replace(".", ",")


def _ativar_janela_area_segura(
    pyautogui_mod: Any, x_cliente: int, y_cliente: int, largura: int, logger: logging.Logger
) -> None:
    """Clica no cabeçalho não-interativo da janela para ativá-la preservando o foco no 1º campo."""
    alvo_x = x_cliente + max(10, largura // 2)
    alvo_y = y_cliente + 18
    if alvo_x <= 0 or alvo_y <= 0:
        logger.info(
            f"Janela ERP ativa via X11 (coordenada {alvo_x}, {alvo_y}); mantendo foco nativo."
        )
        return

    pyautogui_mod.moveTo(alvo_x, alvo_y, duration=0.1)
    pyautogui_mod.click(alvo_x, alvo_y)
    time.sleep(0.15)
    logger.info(f"Janela ERP ativada em ({alvo_x}, {alvo_y}) com foco no campo 'ID do pagamento'.")


def _ativar_janela_erp_windows(pyautogui_mod: Any, logger: logging.Logger) -> bool:
    """Localiza e ativa a janela do ERP no Windows mesmo se o terminal estiver maximizado."""
    if not hasattr(pyautogui_mod, "getWindowsWithTitle"):
        return False

    janelas = pyautogui_mod.getWindowsWithTitle(TITULO_JANELA_ERP)
    if not janelas:
        return False

    janela = janelas[0]
    if getattr(janela, "isMinimized", False):
        janela.restore()

    pyautogui_mod.press("alt")
    janela.activate()
    time.sleep(0.3)

    offset_titulo = max(0, janela.height - 300)
    x_cliente = janela.left + max(0, (janela.width - 480) // 2)
    y_cliente = janela.top + offset_titulo
    _ativar_janela_area_segura(pyautogui_mod, x_cliente, y_cliente, 480, logger)
    return True


def _ativar_janela_erp_x11(pyautogui_mod: Any, logger: logging.Logger) -> bool:
    """Localiza e ativa a janela do ERP no Linux/Docker (Xvfb)/WSLg via python-xlib."""
    try:
        from Xlib import X, display, protocol
    except ImportError:
        return False

    disp = None
    try:
        disp = display.Display()
        root = disp.screen().root
        atom_utf8_name = disp.intern_atom("_NET_WM_NAME")
        atom_active_window = disp.intern_atom("_NET_ACTIVE_WINDOW")

        def _buscar_janela(janela_x11):
            try:
                nome = janela_x11.get_wm_name()
                if isinstance(nome, bytes):
                    nome = nome.decode("utf-8", errors="ignore")
                if not nome:
                    prop = janela_x11.get_full_property(atom_utf8_name, 0)
                    if prop and prop.value:
                        if isinstance(prop.value, bytes):
                            nome = prop.value.decode("utf-8", errors="ignore")
                        elif isinstance(prop.value, str):
                            nome = prop.value
                if nome and TITULO_JANELA_ERP in nome:
                    return janela_x11
                for filha in janela_x11.query_tree().children:
                    encontrada = _buscar_janela(filha)
                    if encontrada is not None:
                        return encontrada
            except Exception:
                return None
            return None

        alvo = _buscar_janela(root)
        if alvo is None:
            return False

        alvo.map()
        alvo.configure(stack_mode=X.Above)

        evento_ativacao = protocol.event.ClientMessage(
            window=alvo,
            client_type=atom_active_window,
            data=(32, [1, X.CurrentTime, 0, 0, 0]),
        )
        root.send_event(evento_ativacao, event_mask=X.SubstructureRedirectMask | X.SubstructureNotifyMask)
        alvo.set_input_focus(X.RevertToParent, X.CurrentTime)
        disp.sync()

        if "WSL_DISTRO_NAME" in os.environ and shutil.which("powershell.exe"):
            subprocess.run(
                [
                    "powershell.exe",
                    "-NoProfile",
                    "-Command",
                    f"(New-Object -ComObject WScript.Shell).AppActivate('{TITULO_JANELA_ERP}')",
                ],
                capture_output=True,
            )

        time.sleep(0.3)

        geom = alvo.get_geometry()
        coords = alvo.translate_coords(root, 0, 0)
        x_janela, y_janela = coords.x, coords.y

        if x_janela == 0 and y_janela == 0:
            atual = alvo
            while atual and atual.id != root.id:
                g = atual.get_geometry()
                x_janela += g.x
                y_janela += g.y
                atual = atual.query_tree().parent

        offset_titulo = max(0, geom.height - 300)
        x_cliente = x_janela + max(0, (geom.width - 480) // 2)
        y_cliente = y_janela + offset_titulo
        _ativar_janela_area_segura(pyautogui_mod, x_cliente, y_cliente, min(480, geom.width), logger)
        return True
    finally:
        if disp is not None:
            try:
                disp.close()
            except Exception:
                pass


def _localizar_e_ativar_janela_erp(pyautogui_mod: Any, logger: logging.Logger) -> bool:
    """Verifica se a janela do ERP Desktop está aberta e traz o foco para ela."""
    if os.name == "nt":
        return _ativar_janela_erp_windows(pyautogui_mod, logger)
    return _ativar_janela_erp_x11(pyautogui_mod, logger)


def _carregar_pagamentos_aprovados(caminho_lote: Path) -> list[dict[str, str]]:
    """Lê lote_resultado.csv e retorna apenas os registros APROVADO na ordem do arquivo."""
    if not caminho_lote.exists():
        raise FileNotFoundError(
            f"Arquivo {caminho_lote} não encontrado. Execute 'python main.py lote' antes."
        )

    aprovados: list[dict[str, str]] = []
    with caminho_lote.open("r", encoding="utf-8", newline="") as arquivo:
        leitor = csv.DictReader(arquivo)
        for linha in leitor:
            if linha.get("status", "").strip().upper() == "APROVADO":
                aprovados.append(linha)
    return aprovados


def executar_desktop(logger: logging.Logger) -> None:
    """Lança os pagamentos aprovados no ERP Legado Desktop exclusivamente via PyAutoGUI."""
    pyautogui_mod = _carregar_pyautogui()
    pyautogui_mod.FAILSAFE = True
    pyautogui_mod.PAUSE = settings.PYAUTOGUI_PAUSE

    caminho_lote = settings.DIR_SAIDA / "lote_resultado.csv"
    aprovados = _carregar_pagamentos_aprovados(caminho_lote)
    logger.info(f"Pagamentos com status APROVADO encontrados para lançamento: {len(aprovados)}.")

    if not _localizar_e_ativar_janela_erp(pyautogui_mod, logger):
        mensagem_erro = (
            f"Janela '{TITULO_JANELA_ERP}' não está aberta. "
            "Inicie 'python sistema/erp_desktop.py' antes de executar o comando desktop."
        )
        logger.error(mensagem_erro)
        raise RuntimeError(mensagem_erro)

    dir_evidencias = settings.DIR_SAIDA / "evidencias"
    dir_evidencias.mkdir(parents=True, exist_ok=True)

    evidencia_antes = dir_evidencias / "01_antes_lancamentos.png"
    pyautogui_mod.screenshot(str(evidencia_antes))
    logger.info(f"Evidência inicial salva em {evidencia_antes}.")

    if not aprovados:
        evidencia_depois = dir_evidencias / "02_apos_lancamentos.png"
        pyautogui_mod.screenshot(str(evidencia_depois))
        logger.info("Nenhum pagamento aprovado para lançar. Total lançado: 0.")
        return

    lancados = 0
    for item in aprovados:
        id_pagamento = item["id_pagamento"].strip().upper()
        cnpj = _formatar_cnpj_erp(item["cnpj"])
        valor = _formatar_valor_erp(item["valor"])
        vencimento = item["vencimento"].strip()

        pyautogui_mod.write(id_pagamento, interval=0.02)
        pyautogui_mod.press("tab")
        pyautogui_mod.write(cnpj, interval=0.02)
        pyautogui_mod.press("tab")
        pyautogui_mod.write(valor, interval=0.02)
        pyautogui_mod.press("tab")
        pyautogui_mod.write(vencimento, interval=0.02)
        pyautogui_mod.press("enter")

        lancados += 1
        logger.info(
            f"Pagamento {id_pagamento} lançado no ERP Desktop "
            f"(CNPJ: {cnpj} | Valor: {valor} | Vencimento: {vencimento})."
        )

    time.sleep(0.3)
    evidencia_depois = dir_evidencias / "02_apos_lancamentos.png"
    pyautogui_mod.screenshot(str(evidencia_depois))
    logger.info(f"Evidência final salva em {evidencia_depois}.")
    logger.info(f"Processamento desktop concluído: {lancados} registros lançados.")
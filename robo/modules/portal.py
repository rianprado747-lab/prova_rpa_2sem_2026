import csv
import logging
import os
from pathlib import Path
import shutil
from urllib.parse import urljoin

from selenium import webdriver
from selenium.common.exceptions import TimeoutException, WebDriverException
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import Select, WebDriverWait

from config import settings
from modules.estado import obter_item_estado, registrar_item_estado

CENTROS_CUSTO_POR_CATEGORIA: dict[str, str] = {
    "Tecnologia": "CC-100",
    "Limpeza": "CC-200",
    "Logistica": "CC-300",
    "Escritorio": "CC-400",
    "Marketing": "CC-500",
}


def _converter_valor_brl_para_float(texto_valor: str) -> float:
    """Converte texto monetário exibido no portal ('1.250,00') para float (1250.0)."""
    limpo = texto_valor.replace("R$", "").strip().replace(".", "").replace(",", ".")
    return round(float(limpo), 2)


def _criar_driver() -> webdriver.Chrome:
    """Instancia o WebDriver de forma portável (WSL/Debian, Ubuntu, Docker e Windows)."""
    opcoes = Options()
    if settings.SELENIUM_HEADLESS:
        opcoes.add_argument("--headless=new")
    opcoes.add_argument("--no-sandbox")
    opcoes.add_argument("--disable-dev-shm-usage")
    opcoes.add_argument("--window-size=1280,900")

    # 1. Respeita variáveis de ambiente caso o container do professor as defina
    binario = os.getenv("CHROME_BIN", "").strip()
    driver_path = os.getenv("CHROMEDRIVER_PATH", "").strip()

    # 2. No Linux (WSL Debian, Ubuntu ou container), procura o navegador instalado
    if not binario and os.name != "nt":
        for candidato in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
            encontrado = shutil.which(candidato)
            if encontrado:
                binario = encontrado
                break

    # 3. Se estiver usando Chromium do sistema, pareia com o chromedriver do sistema
    if not driver_path and os.name != "nt" and "chromium" in binario:
        for candidato_driver in ("chromedriver", "/usr/bin/chromedriver", "/usr/lib/chromium-browser/chromedriver"):
            encontrado = shutil.which(candidato_driver) or (
                candidato_driver if Path(candidato_driver).exists() else ""
            )
            if encontrado:
                driver_path = encontrado
                break

    if binario:
        opcoes.binary_location = binario

    if driver_path:
        return webdriver.Chrome(service=Service(driver_path), options=opcoes)

    # 4. No Windows ou em Linux com Google Chrome, deixa o Selenium Manager gerenciar o driver
    return webdriver.Chrome(options=opcoes)


def _realizar_login(driver: webdriver.Chrome, wait: WebDriverWait, logger: logging.Logger) -> None:
    """Autentica no portal e aguarda o redirecionamento assíncrono para faturas.html."""
    logger.info(f"Acessando portal de login: {settings.PORTAL_URL}")
    driver.get(settings.PORTAL_URL)

    campo_usuario = wait.until(EC.visibility_of_element_located((By.CSS_SELECTOR, "input#usuario")))
    campo_senha = wait.until(EC.visibility_of_element_located((By.CSS_SELECTOR, "input#senha")))
    botao_entrar = wait.until(EC.element_to_be_clickable((By.XPATH, "//button[@id='entrar']")))

    campo_usuario.clear()
    campo_usuario.send_keys(settings.PORTAL_USUARIO)
    campo_senha.clear()
    campo_senha.send_keys(settings.PORTAL_SENHA)
    botao_entrar.click()

    wait.until(EC.url_contains("faturas.html"))
    logger.info("Login realizado com sucesso no Portal de Fornecedores.")


def _extrair_pendencias(
    driver: webdriver.Chrome, wait: WebDriverWait, logger: logging.Logger
) -> list[dict[str, str]]:
    """Percorre todas as páginas da tabela JS e extrai as faturas pendentes."""
    pendencias: list[dict[str, str]] = []
    pagina = 1

    while True:
        wait.until(EC.invisibility_of_element_located((By.CSS_SELECTOR, "#carregando")))
        wait.until(EC.visibility_of_element_located((By.CSS_SELECTOR, "#conteudo")))
        linhas = wait.until(
            EC.presence_of_all_elements_located((By.XPATH, "//table[@id='tabela-faturas']/tbody/tr"))
        )

        for linha in linhas:
            numero = linha.find_element(By.CSS_SELECTOR, "td.numero").text.strip()
            fornecedor = linha.find_element(By.CSS_SELECTOR, "td.fornecedor").text.strip()
            cnpj = linha.find_element(By.CSS_SELECTOR, "td.cnpj").text.strip()
            categoria = linha.find_element(By.CSS_SELECTOR, "td.categoria").text.strip()
            valor_texto = linha.find_element(By.CSS_SELECTOR, "td.valor").text.strip()
            vencimento = linha.find_element(By.CSS_SELECTOR, "td.vencimento").text.strip()

            valor_float = _converter_valor_brl_para_float(valor_texto)
            pendencias.append(
                {
                    "numero": numero,
                    "fornecedor": fornecedor,
                    "cnpj": cnpj,
                    "categoria": categoria,
                    "valor": f"{valor_float:.2f}",
                    "vencimento": vencimento,
                }
            )

        logger.info(f"Página {pagina} do portal extraída ({len(linhas)} faturas).")

        botao_proxima = driver.find_element(By.XPATH, "//button[@id='proxima']")
        if botao_proxima.get_attribute("disabled") is not None:
            break

        primeira_linha_atual = linhas[0]
        botao_proxima.click()
        wait.until(EC.staleness_of(primeira_linha_atual))
        pagina += 1

    return pendencias


def _aprovar_fatura(
    driver: webdriver.Chrome,
    wait: WebDriverWait,
    fatura: dict[str, str],
    logger: logging.Logger,
) -> tuple[str, str]:
    """Executa o fluxo de aprovação de uma fatura e retorna (centro_custo, protocolo)."""
    numero = fatura["numero"]
    categoria = fatura["categoria"]
    centro_custo = CENTROS_CUSTO_POR_CATEGORIA.get(categoria, "")
    if not centro_custo:
        raise ValueError(f"Categoria desconhecida para mapeamento de centro de custo: '{categoria}'")

    url_aprovar = urljoin(settings.PORTAL_URL, f"aprovar.html?numero={numero}")
    driver.get(url_aprovar)

    # Aguarda o carregamento tardio (800ms) e habilitação do <select>
    wait.until(
        EC.presence_of_element_located(
            (By.XPATH, f"//select[@id='centro-custo']/option[@value='{centro_custo}']")
        )
    )
    select_elemento = wait.until(EC.element_to_be_clickable((By.CSS_SELECTOR, "select#centro-custo")))
    Select(select_elemento).select_by_value(centro_custo)

    # Alterna para o iframe da observação e garante o retorno ao conteúdo principal
    wait.until(EC.frame_to_be_available_and_switch_to_it((By.CSS_SELECTOR, "iframe#frame-observacao")))
    try:
        campo_obs = wait.until(EC.visibility_of_element_located((By.XPATH, "//textarea[@id='observacao']")))
        campo_obs.clear()
        campo_obs.send_keys(f"Aprovado pelo robo - RA {settings.RA}")
    finally:
        driver.switch_to.default_content()

    # Submete aprovação e aceita o diálogo confirm nativo do navegador
    botao_aprovar = wait.until(EC.element_to_be_clickable((By.XPATH, "//button[@id='aprovar']")))
    botao_aprovar.click()

    alerta = wait.until(EC.alert_is_present())
    alerta.accept()

    # Abre comprovante em nova aba, lê o protocolo e retorna para a aba original
    link_comprovante = wait.until(EC.element_to_be_clickable((By.CSS_SELECTOR, "a#link-comprovante")))
    aba_original = driver.current_window_handle
    abas_antes = set(driver.window_handles)

    link_comprovante.click()
    wait.until(lambda d: len(d.window_handles) > len(abas_antes))

    nova_aba = (set(driver.window_handles) - abas_antes).pop()
    protocolo = ""
    try:
        driver.switch_to.window(nova_aba)
        elemento_protocolo = wait.until(
            EC.visibility_of_element_located((By.CSS_SELECTOR, "strong#protocolo"))
        )
        wait.until(lambda d: bool(elemento_protocolo.text.strip()))
        protocolo = elemento_protocolo.text.strip()
    finally:
        if driver.current_window_handle != aba_original:
            driver.close()
        driver.switch_to.window(aba_original)

    logger.info(f"Fatura {numero} aprovada | Centro de Custo: {centro_custo} | Protocolo: {protocolo}")
    return centro_custo, protocolo


def _salvar_csv(caminho: Path, colunas: list[str], registros: list[dict[str, str]]) -> None:
    """Grava arquivo CSV em UTF-8, separado por vírgula, sem coluna de índice."""
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with caminho.open("w", encoding="utf-8", newline="") as arquivo:
        escritor = csv.DictWriter(arquivo, fieldnames=colunas, lineterminator="\n")
        escritor.writeheader()
        escritor.writerows(registros)


def executar_portal(logger: logging.Logger) -> None:
    """Orquestra login, extração paginada e aprovação de faturas no Portal de Fornecedores."""
    driver: webdriver.Chrome | None = None
    try:
        driver = _criar_driver()
        wait = WebDriverWait(driver, settings.TIMEOUT_SEGUNDOS)

        _realizar_login(driver, wait, logger)
        pendencias = _extrair_pendencias(driver, wait, logger)

        caminho_pendencias = settings.DIR_SAIDA / "portal_pendencias.csv"
        _salvar_csv(
            caminho_pendencias,
            ["numero", "fornecedor", "cnpj", "categoria", "valor", "vencimento"],
            pendencias,
        )
        logger.info(f"Extraídas {len(pendencias)} pendências em {caminho_pendencias}.")

        aprovacoes: list[dict[str, str]] = []
        for fatura in pendencias:
            numero = fatura["numero"]

            # Idempotência: se já foi aprovada em execução anterior, mantém centro_custo e protocolo
            salvo = obter_item_estado("portal", numero)
            if salvo and salvo.get("status") == "APROVADA":
                logger.info(
                    f"Fatura {numero} já aprovada em estado.json -> mantendo "
                    f"centro_custo={salvo.get('centro_custo')} e protocolo={salvo.get('protocolo')}."
                )
                aprovacoes.append(
                    {
                        "numero": numero,
                        "centro_custo": salvo.get("centro_custo", ""),
                        "status": "APROVADA",
                        "protocolo": salvo.get("protocolo", ""),
                    }
                )
                continue

            valor = float(fatura["valor"])

            if valor > settings.LIMITE_ALCADA:
                logger.warning(
                    f"Fatura {numero} (R$ {valor:.2f}) excede LIMITE_ALCADA "
                    f"(R$ {settings.LIMITE_ALCADA:.2f}) -> AGUARDANDO_HUMANO."
                )
                aprovacoes.append(
                    {
                        "numero": numero,
                        "centro_custo": "",
                        "status": "AGUARDANDO_HUMANO",
                        "protocolo": "",
                    }
                )
                continue

            try:
                centro_custo, protocolo = _aprovar_fatura(driver, wait, fatura, logger)
                registro = {
                    "numero": numero,
                    "centro_custo": centro_custo,
                    "status": "APROVADA",
                    "protocolo": protocolo,  
                }
                # Grava incrementalmente em estado.json assim que a aprovação conclui
                registrar_item_estado("portal", numero, registro)
                aprovacoes.append(registro)
            except (TimeoutException, WebDriverException, ValueError) as erro:
                logger.error(f"Falha ao aprovar fatura {numero}: {erro}")

        caminho_aprovacoes = settings.DIR_SAIDA / "portal_aprovacoes.csv"
        _salvar_csv(
            caminho_aprovacoes,
            ["numero", "centro_custo", "status", "protocolo"],
            aprovacoes,
        )
        logger.info(f"Processamento do portal concluído: {len(aprovacoes)} registros em {caminho_aprovacoes}.")
    finally:
        if driver is not None:
            driver.quit()
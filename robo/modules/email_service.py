from collections import Counter
import csv
from email.message import EmailMessage
import logging
from pathlib import Path
import smtplib

import openpyxl

from config import settings


def _contar_por_coluna(caminho_csv: Path, coluna: str) -> Counter[str]:
    """Lê um CSV UTF-8 e contabiliza a quantidade de registros por valor de uma coluna."""
    contagem: Counter[str] = Counter()
    if not caminho_csv.exists():
        return contagem

    with caminho_csv.open("r", encoding="utf-8", newline="") as arquivo:
        leitor = csv.DictReader(arquivo)
        for linha in leitor:
            valor = (linha.get(coluna) or "DESCONHECIDO").strip()
            contagem[valor] += 1
    return contagem


def _resumir_catalogo(caminho_csv: Path) -> tuple[int, int]:
    """Retorna (total_produtos, total_em_promocao) a partir de catalogo.csv."""
    total = 0
    promocao = 0
    if not caminho_csv.exists():
        return total, promocao

    with caminho_csv.open("r", encoding="utf-8", newline="") as arquivo:
        leitor = csv.DictReader(arquivo)
        for linha in leitor:
            total += 1
            if (linha.get("em_promocao") or "").strip().lower() == "sim":
                promocao += 1
    return total, promocao


def _resumir_planilha_faturas(caminho_xlsx: Path) -> dict[str, int]:
    """Conta as linhas de dados das abas faturas, pendencias e anomalias do Excel."""
    if not caminho_xlsx.exists():
        raise FileNotFoundError(
            f"Relatório {caminho_xlsx} não encontrado. Execute 'python main.py faturas' antes."
        )

    wb = openpyxl.load_workbook(caminho_xlsx, read_only=True, data_only=True)
    try:
        resumo: dict[str, int] = {}
        for aba in ("faturas", "pendencias", "anomalias"):
            if aba in wb.sheetnames:
                ws = wb[aba]
                # Desconta a linha de cabeçalho (row 1)
                linhas_dados = max(0, ws.max_row - 1)
                resumo[aba] = linhas_dados
            else:
                resumo[aba] = 0
        return resumo
    finally:
        wb.close()


def _formatar_contadores(contagem: Counter[str]) -> str:
    """Formata um Counter em linhas legíveis para o corpo do e-mail."""
    if not contagem:
        return "  - Nenhum registro encontrado"
    return "\n".join(f"  - {chave}: {qtd}" for chave, qtd in sorted(contagem.items()))


def _montar_corpo_resumo(logger: logging.Logger) -> tuple[str, Path]:
    """Consolida os indicadores de todas as etapas e retorna (texto_corpo, caminho_anexo)."""
    dir_saida = settings.DIR_SAIDA

    status_lotes = _contar_por_coluna(dir_saida / "lote_resultado.csv", "status")
    status_erp = _contar_por_coluna(dir_saida / "lancamentos_erp.csv", "status")
    status_portal = _contar_por_coluna(dir_saida / "portal_aprovacoes.csv", "status")
    total_produtos, total_promocao = _resumir_catalogo(dir_saida / "catalogo.csv")

    caminho_excel = dir_saida / "relatorio_faturas.xlsx"
    resumo_excel = _resumir_planilha_faturas(caminho_excel)

    corpo = (
        f"Olá,\n\n"
        f"Segue o resumo consolidado da execução do robô {settings.BOT_NAME} (RA {settings.RA}):\n\n"
        f"1. PAGAMENTOS POR STATUS (Lotes)\n"
        f"{_formatar_contadores(status_lotes)}\n\n"
        f"2. FATURAS PDF & RELATÓRIO EXCEL\n"
        f"  - Faturas válidas extraídas: {resumo_excel['faturas']}\n"
        f"  - Faturas pendentes (ilegíveis/cadastro/campos): {resumo_excel['pendencias']}\n"
        f"  - Anomalias detectadas: {resumo_excel['anomalias']}\n\n"
        f"3. LANÇAMENTOS NA API DO ERP\n"
        f"{_formatar_contadores(status_erp)}\n\n"
        f"4. APROVAÇÕES NO PORTAL DE FORNECEDORES\n"
        f"{_formatar_contadores(status_portal)}\n\n"
        f"5. CATÁLOGO DE PREÇOS\n"
        f"  - Total de produtos raspados: {total_produtos} ({total_promocao} em promoção)\n\n"
        f"O relatório detalhado (relatorio_faturas.xlsx) segue em anexo.\n\n"
        f"Atenciosamente,\n"
        f"{settings.BOT_NAME}"
    )

    logger.info("Resumo consolidado montado com sucesso para envio por e-mail.")
    return corpo, caminho_excel


def executar_email(logger: logging.Logger) -> None:
    """Monta e envia o e-mail de resumo da execução com relatorio_faturas.xlsx em anexo."""
    corpo, caminho_anexo = _montar_corpo_resumo(logger)

    mensagem = EmailMessage()
    mensagem["From"] = settings.EMAIL_REMETENTE
    mensagem["To"] = settings.EMAIL_DESTINATARIO
    mensagem["Subject"] = f"[RPA ContaFacil] Resumo da execucao - {settings.BOT_NAME}"
    mensagem.set_content(corpo)

    conteudo_anexo = caminho_anexo.read_bytes()
    mensagem.add_attachment(
        conteudo_anexo,
        maintype="application",
        subtype="vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        filename=caminho_anexo.name,
    )

    logger.info(
        f"Conectando ao servidor SMTP {settings.SMTP_HOST}:{settings.SMTP_PORT} "
        f"(TLS={'ativo' if settings.SMTP_USE_TLS else 'desativado'})."
    )

    with smtplib.SMTP(
        settings.SMTP_HOST,
        settings.SMTP_PORT,
        timeout=settings.TIMEOUT_SEGUNDOS,
    ) as servidor:
        servidor.ehlo()
        if settings.SMTP_USE_TLS:
            servidor.starttls()
            servidor.ehlo()

        if settings.SMTP_USUARIO and settings.SMTP_SENHA:
            servidor.login(settings.SMTP_USUARIO, settings.SMTP_SENHA)

        servidor.send_message(mensagem)

    logger.info(
        f"E-mail de resumo enviado com sucesso de {settings.EMAIL_REMETENTE} "
        f"para {settings.EMAIL_DESTINATARIO} (anexo: {caminho_anexo.name})."
    )
from collections import Counter
from datetime import datetime
import logging
from pathlib import Path
import re
from typing import Any

import pandas as pd
from pypdf import PdfReader

from config import settings
from modules.cotacao import obter_cotacoes

CAMPOS_OBRIGATORIOS = [
    "numero",
    "documento",
    "emissao",
    "vencimento",
    "valor_original",
    "email_contato",
]

PADROES_FATURA: dict[str, re.Pattern[str]] = {
    "numero": re.compile(r"\b(NF-\d{4}-\d{4})\b", re.IGNORECASE),
    "documento": re.compile(
        r"(?:CNPJ|Supplier ID|Tax ID)\s*:?\s*(\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}|\d{14}|\d{9})\b",
        re.IGNORECASE,
    ),
    "emissao": re.compile(
        r"(?:Emissao|Emissão|Issue date|(?<!Due )Date)\s*:?\s*(\d{2}/\d{2}/\d{4}|\d{4}-\d{2}-\d{2})",
        re.IGNORECASE,
    ),
    "vencimento": re.compile(
        r"(?:Vencimento|Due date|Due)\s*:?\s*(\d{2}/\d{2}/\d{4}|\d{4}-\d{2}-\d{2})",
        re.IGNORECASE,
    ),
    "valor_original": re.compile(
        r"(?:VALOR TOTAL|Total)\s*:\s*(?:R\$|USD|EUR)?\s*([\d.,]+)",
        re.IGNORECASE,
    ),
    "email_contato": re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"),
}


def normalizar_documento(doc_bruto: str) -> str:
    """Retorna CNPJ com máscara (14 dígitos) ou NIF estrangeiro (9 dígitos)."""
    digitos = re.sub(r"\D", "", doc_bruto or "")
    if len(digitos) == 14:
        return f"{digitos[:2]}.{digitos[2:5]}.{digitos[5:8]}/{digitos[8:12]}-{digitos[12:]}"
    return digitos


def normalizar_data_fatura(data_bruta: str) -> str | None:
    """Converte dd/mm/aaaa ou aaaa-mm-dd para dd/mm/aaaa, validando no calendário."""
    texto = (data_bruta or "").strip()
    for formato in ("%d/%m/%Y", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(texto, formato)
            return dt.strftime("%d/%m/%Y")
        except ValueError:
            continue
    return None


def normalizar_valor_fatura(valor_bruto: str) -> float | None:
    """Trata tanto formato BR (1.500,00) quanto formato US/USD (1,200.00)."""
    texto = (valor_bruto or "").strip()
    if not texto:
        return None

    if "," in texto and "." in texto:
        if texto.rfind(",") > texto.rfind("."):
            limpo = texto.replace(".", "").replace(",", ".")
        else:
            limpo = texto.replace(",", "")
    elif "," in texto:
        limpo = texto.replace(",", ".")
    else:
        limpo = texto

    try:
        valor = round(float(limpo), 2)
        return valor if valor > 0 else None
    except ValueError:
        return None


def extrair_texto_pdf(caminho_pdf: Path) -> str | None:
    """Lê todas as páginas de um PDF. Retorna None se o arquivo estiver corrompido/ilegível."""
    try:
        leitor = PdfReader(str(caminho_pdf))
        paginas = [pagina.extract_text() or "" for pagina in leitor.pages]
        texto = "\n".join(paginas).strip()
        return texto if texto else None
    except Exception:
        return None


def carregar_cadastro_fornecedores(caminho_xlsx: Path) -> dict[str, dict[str, str]]:
    """Lê dados/fornecedores.xlsx e indexa pelo documento normalizado (CNPJ mascarado ou NIF)."""
    df = pd.read_excel(caminho_xlsx, sheet_name="fornecedores", dtype=str)
    cadastro: dict[str, dict[str, str]] = {}

    for _, linha in df.iterrows():
        doc_norm = normalizar_documento(str(linha.get("documento", "")).strip())
        if not doc_norm:
            continue
        cadastro[doc_norm] = {
            "razao_social": str(linha.get("razao_social", "")).strip(),
            "categoria": str(linha.get("categoria", "")).strip(),
            "moeda": str(linha.get("moeda", "BRL")).strip().upper(),
        }

    return cadastro


def extrair_campos_texto(texto: str) -> dict[str, Any]:
    """Aplica as regex nos 3 leiautes e devolve os valores extraídos/normalizados."""
    extraidos: dict[str, Any] = {}

    for campo, padrao in PADROES_FATURA.items():
        match = padrao.search(texto)
        if not match:
            extraidos[campo] = None
            continue

        bruto = match.group(1 if match.lastindex else 0).strip()

        if campo == "numero":
            extraidos[campo] = bruto.upper()
        elif campo == "documento":
            extraidos[campo] = normalizar_documento(bruto)
        elif campo in {"emissao", "vencimento"}:
            extraidos[campo] = normalizar_data_fatura(bruto)
        elif campo == "valor_original":
            extraidos[campo] = normalizar_valor_fatura(bruto)
        elif campo == "email_contato":
            extraidos[campo] = bruto.lower()

    return extraidos


def identificar_anomalias(
    faturas_validas: list[dict[str, Any]],
    limite_alcada: float,
) -> list[dict[str, str]]:
    """Detecta NUMERO_DUPLICADO, VENCIMENTO_ANTES_EMISSAO e VALOR_ACIMA_ALCADA."""
    anomalias: list[dict[str, str]] = []
    contagem_numeros = Counter(item["numero"] for item in faturas_validas)

    for fatura in faturas_validas:
        arquivo = fatura["arquivo"]
        numero = fatura["numero"]

        if contagem_numeros[numero] > 1:
            anomalias.append(
                {
                    "arquivo": arquivo,
                    "tipo": "NUMERO_DUPLICADO",
                    "detalhe": f"Numero {numero} encontrado em {contagem_numeros[numero]} faturas.",
                }
            )

        dt_emissao = datetime.strptime(fatura["emissao"], "%d/%m/%Y")
        dt_vencimento = datetime.strptime(fatura["vencimento"], "%d/%m/%Y")
        if dt_vencimento < dt_emissao:
            anomalias.append(
                {
                    "arquivo": arquivo,
                    "tipo": "VENCIMENTO_ANTES_EMISSAO",
                    "detalhe": f"Vencimento ({fatura['vencimento']}) anterior a emissao ({fatura['emissao']}).",
                }
            )

        if float(fatura["valor_brl"]) > limite_alcada:
            anomalias.append(
                {
                    "arquivo": arquivo,
                    "tipo": "VALOR_ACIMA_ALCADA",
                    "detalhe": f"Valor R$ {fatura['valor_brl']:.2f} excede alcada de R$ {limite_alcada:.2f}.",
                }
            )

    anomalias.sort(key=lambda item: (item["arquivo"], item["tipo"]))
    return anomalias


def executar_faturas(logger: logging.Logger) -> Path:
    """Processa todos os PDFs de dados/faturas/ e gera robo/saida/relatorio_faturas.xlsx."""
    pasta_faturas = settings.DIR_DADOS / "faturas"
    caminho_fornecedores = settings.DIR_DADOS / "fornecedores.xlsx"

    cadastro = carregar_cadastro_fornecedores(caminho_fornecedores)
    arquivos_pdf = sorted(pasta_faturas.glob("*.pdf"))
    logger.info(f"Iniciando leitura de {len(arquivos_pdf)} faturas PDF em {pasta_faturas}.")

    registros_pre_cotacao: list[dict[str, Any]] = []
    pendencias: list[dict[str, str]] = []

    for pdf_path in arquivos_pdf:
        nome_arquivo = pdf_path.name
        texto = extrair_texto_pdf(pdf_path)

        if texto is None:
            logger.warning(f"Pendência em {nome_arquivo}: ARQUIVO_ILEGIVEL")
            pendencias.append({"arquivo": nome_arquivo, "motivo": "ARQUIVO_ILEGIVEL"})
            continue

        campos = extrair_campos_texto(texto)

        campo_faltante = next(
            (campo for campo in CAMPOS_OBRIGATORIOS if not campos.get(campo)),
            None,
        )
        if campo_faltante:
            motivo = f"CAMPO_AUSENTE:{campo_faltante}"
            logger.warning(f"Pendência em {nome_arquivo}: {motivo}")
            pendencias.append({"arquivo": nome_arquivo, "motivo": motivo})
            continue

        fornecedor = cadastro.get(campos["documento"])
        if not fornecedor:
            logger.warning(f"Pendência em {nome_arquivo}: FORNECEDOR_NAO_CADASTRADO")
            pendencias.append({"arquivo": nome_arquivo, "motivo": "FORNECEDOR_NAO_CADASTRADO"})
            continue

        registros_pre_cotacao.append(
            {
                "arquivo": nome_arquivo,
                "numero": campos["numero"],
                "documento": campos["documento"],
                "razao_social": fornecedor["razao_social"],
                "categoria": fornecedor["categoria"],
                "emissao": campos["emissao"],
                "vencimento": campos["vencimento"],
                "moeda": fornecedor["moeda"],
                "valor_original": campos["valor_original"],
                "email_contato": campos["email_contato"],
            }
        )

    moedas_necessarias = sorted({item["moeda"] for item in registros_pre_cotacao if item["moeda"] != "BRL"})
    cotacoes = obter_cotacoes(logger, moedas_necessarias)

    faturas_validas: list[dict[str, Any]] = []
    for item in registros_pre_cotacao:
        taxa = cotacoes.get(item["moeda"], 1.0)
        valor_brl = round(item["valor_original"] * taxa, 2)
        faturas_validas.append(
            {
                "arquivo": item["arquivo"],
                "numero": item["numero"],
                "documento": item["documento"],
                "razao_social": item["razao_social"],
                "categoria": item["categoria"],
                "emissao": item["emissao"],
                "vencimento": item["vencimento"],
                "moeda": item["moeda"],
                "valor_original": item["valor_original"],
                "cotacao": taxa,
                "valor_brl": valor_brl,
                "email_contato": item["email_contato"],
            }
        )
        logger.info(
            f"Fatura processada: {item['arquivo']} | {item['numero']} | "
            f"{item['moeda']} {item['valor_original']:.2f} -> BRL {valor_brl:.2f}"
        )

    faturas_validas.sort(key=lambda item: item["numero"])
    pendencias.sort(key=lambda item: item["arquivo"])
    anomalias = identificar_anomalias(faturas_validas, settings.LIMITE_ALCADA)

    colunas_faturas = [
        "arquivo",
        "numero",
        "documento",
        "razao_social",
        "categoria",
        "emissao",
        "vencimento",
        "moeda",
        "valor_original",
        "cotacao",
        "valor_brl",
        "email_contato",
    ]
    df_faturas = pd.DataFrame(faturas_validas, columns=colunas_faturas)
    df_pendencias = pd.DataFrame(pendencias, columns=["arquivo", "motivo"])
    df_anomalias = pd.DataFrame(anomalias, columns=["arquivo", "tipo", "detalhe"])

    if not df_faturas.empty:
        df_resumo = (
            df_faturas.groupby("razao_social", as_index=False)
            .agg(
                qtd_faturas=("numero", "count"),
                total_brl=("valor_brl", lambda s: round(float(s.sum()), 2)),
            )
            .sort_values(by="total_brl", ascending=False)
        )
    else:
        df_resumo = pd.DataFrame(columns=["razao_social", "qtd_faturas", "total_brl"])

    caminho_saida = settings.DIR_SAIDA / "relatorio_faturas.xlsx"
    caminho_saida.parent.mkdir(parents=True, exist_ok=True)

    with pd.ExcelWriter(caminho_saida, engine="openpyxl") as writer:
        df_faturas.to_excel(writer, sheet_name="faturas", index=False)
        df_pendencias.to_excel(writer, sheet_name="pendencias", index=False)
        df_resumo.to_excel(writer, sheet_name="resumo_fornecedor", index=False)
        df_anomalias.to_excel(writer, sheet_name="anomalias", index=False)

    logger.info(
        f"Relatório Excel gerado em {caminho_saida}: "
        f"{len(df_faturas)} faturas, {len(df_pendencias)} pendências, {len(df_anomalias)} anomalias."
    )
    return caminho_saida
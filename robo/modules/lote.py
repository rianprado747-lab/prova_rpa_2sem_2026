from datetime import datetime
import re
import csv
import logging
from pathlib import Path
import openpyxl
from config import settings
from typing import Optional # Tipo de dado para indicar que um valor pode ser do tipo especificado ou None quando não há valor presente

def normalizar_valor(valor_bruto: str) -> Optional[float]:
    """
    Converte strings com 'R$', '450.9', ou '830.40' em float.
    Retorna None se o valor for vazio ou não numérico
    """
    if valor_bruto is None: #Proteção caso alguma célula venha como None em vez de string
        return None

    texto = valor_bruto.strip() # Remove espaços em branco
    texto = re.sub(r'r\$', '', texto, flags=re.IGNORECASE).strip()#apaga R$ ou r$ e remove espaço que sobra
    texto = texto.replace(' ', '')#elimina espaços internos

    if not texto:#Se célula vazia retorna None
        return None

    if ',' in texto:# se houver virgula é padrão brasileiro, removemos o ponto de milhar e trocamos a virgula pelo ponto decimal
        texto = texto.replace('.', '').replace(',', '.')

    try:#Tenta converter pra float com duas casas decimais
        return round(float(texto), 2)
    except ValueError:
        return None

def normalizar_data(data_bruta: str) -> Optional[str]:
    """
    Converte 'dd/mm/aaaa' ou 'aaaa-mm-dd' para 'dd/mm/aaaa'.
    Retorna None se a data for inválida ou inexistente no calendário.
    """
    if not data_bruta:
        return None

    texto = data_bruta.strip()
    for formato in ('%d/%m/%Y', '%Y-%m-%d'):# testa os dois formatos aceitos no projeto
        try:
            data_convertida = datetime.strptime(texto, formato)#assim que um formato funciona, formata a data de volta como string
            return data_convertida.strftime('%d/%m/%Y')
        except ValueError:# caso o primeiro formato falhar, ignora o erro e tenta o próximo
            continue
    return None # caso nenhum formato funcione, retorna None

def validar_cnpj(cnpj_bruto:str) -> bool:
    """
    Valida se o CNPJ possui dígitos e se os dois dígitos verificadores conferem.
    """
    digitos = re.sub(r'\D', '', cnpj_bruto or '') # Remove tudo que não é digito numerico '\D'

    if len(digitos) != 14 or len(set(digitos)) == 1: # Precisa ter exatamente 14 digitos que não se repetem
        return False

    pesos_dv1 = [5,4,3,2,9,8,7,6,5,4,3,2]
    soma_dv1 = sum(int(d) * p for d, p in zip(digitos[:12], pesos_dv1))
    resto_dv1 = soma_dv1 % 11
    dv1 = 0 if resto_dv1 < 2 else 11 - resto_dv1

    pesos_dv2 = [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    soma_dv2 = sum(int(d) * p for d, p in zip(digitos[:13], pesos_dv2))
    resto_dv2 = soma_dv2 % 11
    dv2 = 0 if resto_dv2 < 2 else 11 - resto_dv2

    return digitos[-2:] == f'{dv1}{dv2}'

def formatar_cnpj(cnpj_bruto: str) -> str:
    """
    Formata 14 dígitos no padrão 00.000.000/0000-00.
    """
    d = re.sub(r'\D', '', cnpj_bruto or '')
    if len(d) != 14:
        return (cnpj_bruto or '').strip()
    return f'{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}'

def carregar_fornecedores(caminho_xlsx: Path) -> dict[str, dict[str, str]]:
    """
    Lê a aba 'fornecedores' de fornecedores.xlsx e indexa apenas os fornecedores
    nacionais (14 dígitos) pelos dígitos limpos do CNPJ.
    """
    wb = openpyxl.load_workbook(caminho_xlsx, data_only=True)
    aba = wb["fornecedores"]

    fornecedores: dict[str, dict[str, str]] = {}
    for linha in aba.iter_rows(min_row=2, values_only=True):
        if not linha or not linha[0]:
            continue
        documento = str(linha[0]).strip()
        digitos = re.sub(r"\D", "", documento)
        if len(digitos) != 14: # ignora os estrangeiros com NIF para que o cadastro de lotes tenha apenas CNPJs válidos
            continue

        fornecedores[digitos] = {
            "razao_social": str(linha[1] or "").strip(),
            "categoria": str(linha[2] or "").strip(),
        }

    wb.close()
    return fornecedores


def processar_arquivo_lote(
    caminho_csv: Path,
    fornecedores: dict[str, dict[str, str]],
    limite_alcada: float,
    limite_marketing: float,
    logger: logging.Logger,
) -> list[dict[str, str]]:
    """
    Processa um único arquivo CSV de lote aplicando as 5 regras de negócio.
    Interrompe o arquivo atual com break se encontrar ERRO_CRITICO.
    """
    resultados: list[dict[str, str]] = []
    nome_lote = caminho_csv.stem

    with caminho_csv.open(mode="r", encoding="utf-8", newline="") as arquivo:
        leitor = csv.DictReader(arquivo, delimiter=";")

        for linha in leitor:
            id_pag = (linha.get("id_pagamento") or "").strip()
            cnpj_raw = (linha.get("cnpj_fornecedor") or "").strip()
            valor_raw = (linha.get("valor") or "").strip()
            venc_raw = (linha.get("vencimento") or "").strip()

            valor = normalizar_valor(valor_raw)
            vencimento = normalizar_data(venc_raw)

            # Regra 1: valor ausente/<= 0 ou data inválida -> ERRO_CRITICO e break no arquivo
            if valor is None or valor <= 0 or vencimento is None:
                logger.error(
                    f"[{nome_lote}] {id_pag}: ERRO_CRITICO (valor='{valor_raw}', vencimento='{venc_raw}'). "
                    "Interrompendo processamento deste lote."
                )
                resultados.append({
                    "lote": nome_lote,
                    "id_pagamento": id_pag,
                    "cnpj": "",
                    "valor": "",
                    "vencimento": "",
                    "status": "ERRO_CRITICO",
                })
                for restante in leitor:
                    id_restante = (restante.get("id_pagamento") or "").strip()
                    resultados.append({
                        "lote": nome_lote,
                        "id_pagamento": id_restante,
                        "cnpj": "",
                        "valor": "",
                        "vencimento": "",
                        "status": "NAO_PROCESSADO",
                    })
                break

            # Regra 2: CNPJ matematicamente inválido ou ausente no cadastro -> REJEITADO_CADASTRO
            digitos_cnpj = re.sub(r"\D", "", cnpj_raw)
            if not validar_cnpj(cnpj_raw) or digitos_cnpj not in fornecedores:
                logger.warning(f"[{nome_lote}] {id_pag}: REJEITADO_CADASTRO (cnpj='{cnpj_raw}').")
                resultados.append({
                    "lote": nome_lote,
                    "id_pagamento": id_pag,
                    "cnpj": cnpj_raw,
                    "valor": f"{valor:.2f}",
                    "vencimento": vencimento,
                    "status": "REJEITADO_CADASTRO",
                })
                continue

            cnpj_formatado = formatar_cnpj(cnpj_raw)
            valor_formatado = f"{valor:.2f}"
            categoria = fornecedores[digitos_cnpj]["categoria"]

            # Regra 3 e Regra 4: Alçada geral e alçada específica de Marketing
            if valor > limite_alcada:
                status = "AUDITORIA"
            elif categoria.lower() == "marketing" and valor > limite_marketing:
                status = "AUDITORIA"
            else:
                # Regra 5: Aprovado
                status = "APROVADO"

            resultados.append({
                "lote": nome_lote,
                "id_pagamento": id_pag,
                "cnpj": cnpj_formatado,
                "valor": valor_formatado,
                "vencimento": vencimento,
                "status": status,
            })

    return resultados


def executar_lotes(logger: logging.Logger) -> list[dict[str, str]]:
    """Orquestra a leitura dos fornecedores, o processamento dos lotes e a geração do CSV final."""
    caminho_fornecedores = settings.DIR_DADOS / "fornecedores.xlsx"
    pasta_lotes = settings.DIR_DADOS / "lotes"
    caminho_saida = settings.DIR_SAIDA / "lote_resultado.csv"

    fornecedores = carregar_fornecedores(caminho_fornecedores)
    arquivos_lote = sorted(pasta_lotes.glob("lote_*.csv"))

    if not arquivos_lote:
        raise FileNotFoundError(f"Nenhum arquivo lote_*.csv encontrado em {pasta_lotes}")

    todos_resultados: list[dict[str, str]] = []
    for arquivo_csv in arquivos_lote:
        logger.info(f"Processando arquivo de lote: {arquivo_csv.name}")
        resultados_arquivo = processar_arquivo_lote(
            caminho_csv=arquivo_csv,
            fornecedores=fornecedores,
            limite_alcada=settings.LIMITE_ALCADA,
            limite_marketing=settings.LIMITE_MARKETING,
            logger=logger,
        )
        todos_resultados.extend(resultados_arquivo)

    caminho_saida.parent.mkdir(parents=True, exist_ok=True)
    colunas = ["lote", "id_pagamento", "cnpj", "valor", "vencimento", "status"]
    with caminho_saida.open(mode="w", encoding="utf-8", newline="") as saida:
        escritor = csv.DictWriter(saida, fieldnames=colunas, delimiter=",", lineterminator="\n")
        escritor.writeheader()
        escritor.writerows(todos_resultados)

    logger.info(f"Lotes concluídos: {len(todos_resultados)} linhas gravadas em {caminho_saida}.")
    return todos_resultados
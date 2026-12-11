import logging
from pathlib import Path
from modules.lote import (
    formatar_cnpj,
    normalizar_data,
    normalizar_valor,
    processar_arquivo_lote,
    validar_cnpj,
)


def test_normalizar_valor():
    assert normalizar_valor("R$ 1.250,00") == 1250.00
    assert normalizar_valor("  830.40 ") == 830.40
    assert normalizar_valor("450,9") == 450.90
    assert normalizar_valor("") is None
    assert normalizar_valor("invalido") is None


def test_normalizar_data():
    assert normalizar_data("05/12/2026") == "05/12/2026"
    assert normalizar_data("2026-12-06") == "06/12/2026"
    assert normalizar_data("31/02/2026") is None
    assert normalizar_data("") is None


def test_validar_e_formatar_cnpj():
    assert validar_cnpj("11.222.333/0001-81") is True
    assert validar_cnpj("22333444000181") is True
    assert validar_cnpj("11.222.333/0001-00") is False
    assert validar_cnpj("11.111.111/1111-11") is False
    assert validar_cnpj("12.345.678/0001") is False
    assert formatar_cnpj("22333444000181") == "22.333.444/0001-81"


def test_interrupcao_erro_critico_com_break(tmp_path: Path):
    """Garante que ERRO_CRITICO interrompe o lote atual e marca o restante como NAO_PROCESSADO."""
    csv_teste = tmp_path / "lote_teste.csv"
    csv_teste.write_text(
        "id_pagamento;cnpj_fornecedor;valor;vencimento\n"
        "PG-9001;11.222.333/0001-81;500,00;10/12/2026\n"
        "PG-9002;11.222.333/0001-81;-10,00;11/12/2026\n"
        "PG-9003;11.222.333/0001-81;200,00;12/12/2026\n",
        encoding="utf-8",
    )
    fornecedores = {
        "11222333000181": {"razao_social": "Alfa Tecnologia Ltda", "categoria": "Tecnologia"}
    }
    logger = logging.getLogger("teste_lote")

    resultado = processar_arquivo_lote(
        caminho_csv=csv_teste,
        fornecedores=fornecedores,
        limite_alcada=10000.00,
        limite_marketing=5000.00,
        logger=logger,
    )

    assert len(resultado) == 3
    assert resultado[0]["status"] == "APROVADO"
    assert resultado[1]["status"] == "ERRO_CRITICO"
    assert resultado[1]["valor"] == ""
    assert resultado[2]["status"] == "NAO_PROCESSADO"
    assert resultado[2]["cnpj"] == ""


def test_regras_alcada_marketing_e_cadastro(tmp_path: Path):
    """Valida REJEITADO_CADASTRO, regra de Marketing e variação de LIMITE_ALCADA."""
    csv_teste = tmp_path / "lote_regras.csv"
    csv_teste.write_text(
        "id_pagamento;cnpj_fornecedor;valor;vencimento\n"
        "PG-9101;33.444.555/0001-81;100,00;10/12/2026\n"
        "PG-9102;55666777000181;6.000,00;10/12/2026\n"
        "PG-9103;55666777000181;4.500,00;10/12/2026\n"
        "PG-9104;11.222.333/0001-81;12.000,00;10/12/2026\n",
        encoding="utf-8",
    )
    fornecedores = {
        "11222333000181": {"razao_social": "Alfa Tecnologia Ltda", "categoria": "Tecnologia"},
        "55666777000181": {"razao_social": "Eco Marketing Digital Ltda", "categoria": "Marketing"},
    }
    logger = logging.getLogger("teste_regras")

    resultado_padrao = processar_arquivo_lote(
        caminho_csv=csv_teste,
        fornecedores=fornecedores,
        limite_alcada=10000.00,
        limite_marketing=5000.00,
        logger=logger,
    )

    assert resultado_padrao[0]["status"] == "REJEITADO_CADASTRO"
    assert resultado_padrao[1]["status"] == "AUDITORIA"  # Marketing > 5000
    assert resultado_padrao[2]["status"] == "APROVADO"   # Marketing <= 5000
    assert resultado_padrao[3]["status"] == "AUDITORIA"  # Tecnologia > 10000

    # Alterando LIMITE_ALCADA para 15000.00, PG-9104 passa a ser APROVADO
    resultado_alcada_maior = processar_arquivo_lote(
        caminho_csv=csv_teste,
        fornecedores=fornecedores,
        limite_alcada=15000.00,
        limite_marketing=5000.00,
        logger=logger,
    )
    assert resultado_alcada_maior[3]["status"] == "APROVADO"
import argparse # Le e interpreta argumentos passados na linha de comando
import sys # Permite devolver códigos de saída para o sistema operacional


def executar_comando(comando: str, limpar_estado: bool = False) -> int:
    """Orquestra a execução de cada subcomando e devolve 0 (sucesso) ou 1 (falha)."""
    try:
        # importa as cnfiguracões e o logger para evitar erros de digitação de variáveis de ambiente antes de iniciar a execução'
        from config import settings, exibir_configuracoes
        from modules.estado import limpar_estado as remover_arquivo_estado
        from modules.logger import configurar_logger

        logger = configurar_logger() #inicia o logger corporativo
    except Exception as erro:# se o .env quebrar antes do logger iniciar, o erro será exibido no console
        print(f"[ERRO] Falha ao carregar configurações: {erro}", file=sys.stderr)
        return 1

    try:
        if limpar_estado:
            remover_arquivo_estado(logger)

        if comando == "config":# registra log que o comando config foi chamado e exibe as configurações carregadas
            logger.info("Exibindo configurações carregadas.")
            exibir_configuracoes(settings)
            return 0

        if comando == 'lote':
            from modules.lote import executar_lotes
            
            executar_lotes(logger)
            return 0

        if comando == "catalogo":
            from modules.catalogo import executar_catalogo

            executar_catalogo(logger)
            return 0

        if comando == 'erp':
            from modules.erp_api import executar_erp_api

            executar_erp_api(logger)
            return 0

        if comando == 'portal':
            from modules.portal import executar_portal
            executar_portal(logger)
            return 0

        if comando == 'faturas':
            from modules.faturas import executar_faturas

            executar_faturas(logger)
            return 0

        if comando == 'desktop':
            from modules.desktop import executar_desktop

            executar_desktop(logger)
            return 0

        if comando == "email":
            from modules.email_service import executar_email

            executar_email(logger)
            return 0
            
        if comando == "tudo":# registra log que o comando tudo foi chamado e executa todas as etapas do fluxo completo
            etapas = ["lote", "catalogo", "faturas", "erp", "portal", "email"]
            logger.info("Iniciando execução completa (comando 'tudo').")
            for i, etapa in enumerate(etapas):
                # Limpa o estado apenas na primeira etapa para não apagar o progresso das seguintes
                codigo = executar_comando(etapa, limpar_estado=False)
                if codigo != 0:
                    logger.error(f"Execução interrompida na etapa '{etapa}' (código {codigo}).")
                    return codigo
            logger.info("Execução completa finalizada com sucesso.")
            return 0

        logger.warning(f"Comando '{comando}' ainda não implementado.")
        return 0

    except Exception as erro:# grava o erro no log e devolve código 1 para indicar falha
        logger.exception(f"Erro inesperado ao executar '{comando}': {erro}")
        return 1


def menu_interativo() -> int:
    """Exibe o menu em laço while True quando main.py é chamado sem argumentos."""
    opcoes = {
        "1": "config",
        "2": "lote",
        "3": "desktop",
        "4": "catalogo",
        "5": "faturas",
        "6": "erp",
        "7": "portal",
        "8": "email",
        "9": "tudo",
    }

    while True:
        print("\n=== Robô de Contas a Pagar - ContaFacil BPO ===")
        print("1 - config   (Exibir configurações)")
        print("2 - lote     (Processar lotes de pagamento)")
        print("3 - desktop  (Lançar aprovados no ERP desktop)")
        print("4 - catalogo (Raspar catálogo de preços)")
        print("5 - faturas  (Ler PDFs e gerar relatório Excel)")
        print("6 - erp      (Lançar faturas na API do ERP)")
        print("7 - portal   (Extrair e aprovar faturas no portal)")
        print("8 - email    (Enviar resumo por e-mail)")
        print("9 - tudo     (Executar fluxo completo)")
        print("0 - Sair")

        escolha = input("\nEscolha uma opção: ").strip()

        if escolha == "0":
            print("Encerrando o robô. Até logo!")
            return 0

        if escolha in opcoes:
            executar_comando(opcoes[escolha])
        else:
            print("Opção inválida. Digite um número de 0 a 9.")


def main() -> int:
    # cria o parser de argumentos da linha de comando e define os subcomandos disponíveis
    parser = argparse.ArgumentParser(description="Robô de Contas a Pagar - ContaFacil BPO")
    parser.add_argument(
        "comando",
        nargs="?",# permite que o argumento seja opcional, caso contrário, o menu interativo será exibido
        choices=["config", "lote", "desktop", "catalogo", "faturas", "erp", "portal", "email", "tudo"],
        help="Subcomando para execução não supervisionada",
    )
    parser.add_argument(
        "--limpar-estado",
        action="store_true",
        help="Remove o estado salvo antes de iniciar a execução",
    )
    args = parser.parse_args()

    if args.comando is None:
        return menu_interativo()

    return executar_comando(args.comando, limpar_estado=args.limpar_estado)


if __name__ == "__main__":
    sys.exit(main())
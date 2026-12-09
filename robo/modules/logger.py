import logging
from logging.handlers import RotatingFileHandler
from config import settings
import re

class FiltroDadosSensiveis(logging.Filter):
    """
    Mascara credenciais e tokens antes que o log seja gravado ou exibido.
    """

    def __init__(self, segredos: list[str]) -> None:
        super().__init__()
        self.segredos = [s for s in segredos if s]  # Remove valores None ou vazios

    def filter(self, record: logging.LogRecord) -> bool:
        """
        Filtra a mensagem de log, substituindo os segredos por '***'.
        """
        mensagem = record.getMessage()
        for segredo in self.segredos:
            if segredo in mensagem:
                mensagem = mensagem.replace(segredo, '****')
        # Mascara e-mails no formato usuario@dominio.com -> u***@dominio.com
        mensagem = re.sub(
            r"([a-zA-Z0-9_.+-])([a-zA-Z0-9_.+-]*)(@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+)",
            r"\1****\3",
            mensagem,
        )
        record.msg = mensagem
        record.args = ()  # Limpa os argumentos para evitar formatação adicional
        return True

def configurar_logger(
        nome_logger: str = settings.BOT_NAME,
        nivel: int = logging.INFO,
        ) -> logging.Logger:
    logger = logging.getLogger(nome_logger)
    logger.setLevel(nivel)

    if logger.handlers: # Evita adicionar múltiplos handlers se o logger já estiver configurado
        return logger  

    caminho_log = settings.DIR_SAIDA / 'logs'/ 'robo.log' # Caminho completo do arquivo de log
    caminho_log.parent.mkdir(parents=True, exist_ok=True)  # Cria o diretório se não existir

    formato = logging.Formatter(
        fmt='%(asctime)s | %(levelname)-8s | %(threadName)s | %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )

    # Criamos uma instancia de valores carregados do settings para passar os segredos ao filtro
    segredos = [
        settings.PORTAL_SENHA,
        settings.ERP_API_TOKEN,
        settings.SMTP_SENHA
    ]
    filtro = FiltroDadosSensiveis(segredos)

    handler_arquivo = RotatingFileHandler(
        filename=caminho_log,
        maxBytes=1 * 1024 * 1024,  # 1 MB
        backupCount=3,
        encoding="utf-8",
    )
    handler_arquivo.setFormatter(formato)
    handler_arquivo.addFilter(filtro)

    handler_console = logging.StreamHandler()
    handler_console.setFormatter(formato)
    handler_console.addFilter(filtro)
    # repitimos setFormatter e addFilter para garantir que o filtro seja aplicado a ambos os handlers
    logger.addHandler(handler_arquivo)
    logger.addHandler(handler_console)

    return logger
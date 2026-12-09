from dataclasses import dataclass, fields # usaddo para criar classes de configuração
from pathlib import Path # usado para manipular caminhos de arquivos
import os # usado para acessar variáveis de ambiente
from dotenv import load_dotenv # Carrega as variáveis de ambiente do arquivo .env

ROBO_DIR = Path(__file__).resolve().parents[1] # Caminho para o diretório do projeto
RAIZ_DIR = ROBO_DIR.parent # Caminho para o diretório raiz do projeto

ENV_PATH = ROBO_DIR / '.env' if (ROBO_DIR / '.env').exists() else RAIZ_DIR / '.env'
#verifica se o arquivo .env existe no diretório do projeto, caso contrário, verifica no diretório raiz
load_dotenv(dotenv_path=ENV_PATH, override=False)
# Carrega as variáveis de ambiente do arquivo .env, sem sobrescrever as variáveis já definidas no sistema

CHAVES_SENSIVEIS = {'PORTAL_SENHA', 'ERP_API_TOKEN', 'SMTP_SENHA'}
# Conjunto de chaves sensíveis que não devem ser expostas em logs ou mensagens de erro

def _parse_bool(chave: str, padrao: bool) -> bool:
    """
    Funcao auxiliar para converter uma string em um valor booleano. 
    """
    valor = os.getenv(chave) # procura a variável de ambiente com o nome da chave
    if valor is None or valor.strip() == '':
        return padrao
    normalizado = valor.strip().lower()
    if normalizado in {'1', 'true', 'yes', 'sim', 'on'}:
        return True
    if normalizado in {'0', 'false', 'no', 'nao', 'off'}:
        return False
    raise ValueError(f'Valor booleano inválido para {chave}: "{valor}"') 

def _parse_int(chave: str, padrao: int) -> int:
    """
    Funcao auxiliar para converter uma string em um valor inteiro. 
    """
    valor = os.getenv(chave) # procura a variável de ambiente com o nome da chave
    if valor is None or valor.strip() == '':
        return padrao
    try:
        return int(valor.strip())
    except ValueError:
        raise ValueError(f'Valor inteiro inválido para {chave}: "{valor}"')

def _parse_float(chave: str, padrao: float) -> float:
    """
    Funcao auxiliar para converter uma string em um valor float. 
    """
    valor = os.getenv(chave) # procura a variável de ambiente com o nome da chave
    if valor is None or valor.strip() == '':
        return padrao
    try:
        return float(valor.strip().replace(',', '.')) # substitui vírgula por ponto para conversão
    except ValueError:
        raise ValueError(f'Valor float inválido para {chave}: "{valor}"')

def _parse_str(chave: str, padrao: str = '') -> str:
    """
    Funcao auxiliar para obter uma string de uma variável de ambiente. 
    """
    valor = os.getenv(chave) # procura a variável de ambiente com o nome da chave
    if valor is None:
        return padrao
    return valor.strip()

def _parse_path(chave: str, padrao: Path) -> Path:
    """
    Funcao auxiliar para obter um caminho de arquivo de uma variável de ambiente. 
    """
    valor = os.getenv(chave) # procura a variável de ambiente com o nome da chave
    if valor is None or valor.strip() == '':
        return padrao
    caminho = Path(valor.strip())   
    return caminho if caminho.is_absolute() else (RAIZ_DIR / caminho).resolve()

@dataclass(frozen=True)
class Settings:
    """
    Classe de configuração do projeto, carregando valores de variáveis de ambiente.
    """
    # Identificação 
    BOT_NAME: str
    RA: str
    MAX_RETRIES: int
    TIMEOUT_SEGUNDOS: float
    MODO_PRODUCAO: bool

    # Configurações de bibliotecas web
    SELENIUM_HEADLESS: bool
    PYAUTOGUI_PAUSE: float
    ERP_WORKERS: int

    #Alçadas de negócio
    LIMITE_ALCADA: float
    LIMITE_MARKETING: float

    #Portal de Fonercedores
    PORTAL_URL: str
    PORTAL_USUARIO: str
    PORTAL_SENHA: str

    #Catálogo e APIS
    CATALOGO_URL: str
    COTACAO_API_URL: str
    ERP_API_URL: str
    ERP_API_TOKEN: str

    #Email/SMTP
    SMTP_HOST: str
    SMTP_PORT: int
    SMTP_USE_TLS: bool
    SMTP_USUARIO: str
    SMTP_SENHA: str
    EMAIL_REMETENTE: str
    EMAIL_DESTINATARIOS: str

    #Diretorios 
    DIRETORIO_DADOS: Path
    DIRETORIO_SADIA: Path
    DIRETORIO_ESTADO: Path

def load_settings() -> Settings:
    """
    Carrega as configurações do projeto a partir das variáveis de ambiente.
    """
    return Settings(
        BOT_NAME=_parse_str('BOT_NAME', 'ContaFacilBot'),
        RA=_parse_str('RA', '000000'),
        MAX_RETRIES=_parse_int('MAX_RETRIES', 3),
        TIMEOUT_SEGUNDOS=_parse_float('TIMEOUT_SEGUNDOS', 5.0),
        MODO_PRODUCAO=_parse_bool('MODO_PRODUCAO', False),

        SELENIUM_HEADLESS= _parse_bool('SELENIUM_HEADLESS', False),
        PYAUTOGUI_PAUSE= _parse_float('PYAUTOGUI_PAUSE', 0.5),
        ERP_WORKERS= max(2, _parse_int('ERP_WORKERS', 3)),  # Garante no mínimo 2 workers

        LIMITE_ALCADA=_parse_float('LIMITE_ALCADA', 10000.00),
        LIMITE_MARKETING=_parse_float('LIMITE_MARKETING', 5000.00),

        PORTAL_URL=_parse_str('PORTAL_URL', 'https://localhost:8000/portal/login.html'),
        PORTAL_USUARIO=_parse_str('PORTAL_USUARIO', ''),
        PORTAL_SENHA=_parse_str('PORTAL_SENHA', ''),

        CATALOGO_URL=_parse_str('CATALOGO_URL', 'https://localhost:8000/catalogo/'),
        COTACAO_API_URL=_parse_str('COTACAO_API_URL', 'https://localhost:8000/api/cotacao'),
        ERP_API_URL=_parse_str('ERP_API_URL', 'https://localhost:8000/api/erp/lancamento'),
        ERP_API_TOKEN=_parse_str('ERP_API_TOKEN', ''),

        SMTP_HOST=_parse_str('SMTP_HOST', 'localhost'),
        SMTP_PORT=_parse_int('SMTP_PORT', 1025),
        SMTP_USE_TLS=_parse_bool('SMTP_USE_TLS', False),
        SMTP_USUARIO=_parse_str('SMTP_USUARIO', ''),
        SMTP_SENHA=_parse_str('SMTP_SENHA', ''),
        EMAIL_REMETENTE=_parse_str('EMAIL_REMETENTE', 'remetente@example.com'),
        EMAIL_DESTINATARIOS=_parse_str('EMAIL_DESTINATARIOS', 'destinatario@example.com'),
        DIRETORIO_DADOS=_parse_path('DIRETORIO_DADOS', RAIZ_DIR / 'dados'),
        DIRETORIO_SADIA=_parse_path('DIRETORIO_SADIA', RAIZ_DIR / 'sadia'),
        DIRETORIO_ESTADO=_parse_path('DIRETORIO_ESTADO', RAIZ_DIR / 'estado')
    )

def exibir_configuracoes(settings: Settings) -> None:
    """
    Exibe as configurações carregadas, ocultando valores sensíveis.
    """
    print("Configurações carregadas:")
    for campo in fields(settings):
        valor = getattr(settings, campo.name)
        valor_exibido = '***' if (campo.name in CHAVES_SENSIVEIS and valor) else valor
        print(f"{campo.name}: {valor_exibido} | Tipo: {type(valor)}")

exibir_configuracoes(load_settings())
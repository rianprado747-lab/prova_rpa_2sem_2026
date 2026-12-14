# Robô de Contas a Pagar — ContaFacil BPO

Automação ponta a ponta do processo de **Contas a Pagar** da **ContaFacil BPO**, desenvolvida em Python modular para triagem de lotes CSV, raspagem ética de catálogo web, leitura de faturas PDF com conversão cambial assíncrona, integração via API REST e ERP legado desktop, aprovação de faturas em portal web e envio de relatório executivo por e-mail.

---

## 1. Arquitetura da Solução

### 1.1 Estrutura de Diretórios (`robo/`)
```text
robo/
├── main.py                  # Ponto de entrada (CLI via argparse e menu interativo while True)
├── config/
│   ├── __init__.py          # Exporta settings carregado e exibir_configuracoes
│   └── settings.py          # Leitura tipada de .env / variáveis de ambiente + máscara ****
├── modules/
│   ├── __init__.py
│   ├── logger.py            # Log rotativo (1 MB, 3 backups) + console + filtro LGPD
│   ├── estado.py            # Persistência incremental atômica em estado/estado.json
│   ├── lote.py              # Normalização, validação CNPJ (Módulo 11) e regras de alçada
│   ├── catalogo.py          # Raspagem paginada respeitando robots.txt e Crawl-delay
│   ├── cotacao.py           # Consulta assíncrona paralela (USD-BRL e EUR-BRL)
│   ├── faturas.py           # Extração de PDFs via Regex (3 leiautes) e Excel com 4 abas
│   ├── erp_api.py           # Fila produtor-consumidor (Queue) + retry exponencial (503)
│   ├── portal.py            # Automação web com Selenium (WebDriverWait, Select, iframe, abas)
│   ├── desktop.py           # Automação GUI Tkinter com PyAutoGUI + evidências PNG
│   └── email_service.py     # Envio SMTP consolidado com anexo relatorio_faturas.xlsx
├── saida/
│   ├── evidencias/          # Capturas de tela antes e depois dos lançamentos desktop
│   └── logs/                # robo.log (ignorado no Git)
├── estado/                  # estado.json (ignorado no Git)
├── docs/
│   ├── PDD.md               # Process Definition Document (matriz de viabilidade, AS-IS/TO-BE, riscos)
│   └── USO_DE_IA.md         # Registro de uso de ferramentas de IA
├── tests/
│   └── test_lote.py         # Testes unitários offline (pytest) das regras puras de lote
├── .env.example             # Modelo de variáveis de ambiente sem segredos
├── .gitignore
├── requirements.txt         # Dependências com versões fixadas
└── README.md
```
### 1.2 Diagrama de Módulos e Fluxo de dados
```mermaid
flowchart TD
    ENV[".env / Variáveis Ambiente"]
    CLI["CLI / Menu<br/>(argparse/loop)"]
    MAIN(["main.py<br/>(Orquestrador)"])
    LOG["modules/logger.py<br/>(robo.log + LGPD)"]

    LOTE["lote.py<br/>CSVs + Excel"]
    OUT_LOTE[("lote_resultado.csv")]
    DESK["desktop.py<br/>(PyAutoGUI)"]
    OUT_DESK1[("desktop_lancamentos.csv")]
    OUT_DESK2[("saida/evidencias/*.png")]

    CAT["catalogo.py<br/>robots.txt"]
    OUT_CAT[("catalogo.csv")]

    FAT["faturas.py<br/>PDFs + Regex"]
    COT["cotacao.py<br/>(asyncio.gather)"]
    OUT_FAT[("relatorio_faturas.xlsx")]

    ERP["erp_api.py<br/>Queue + Retry"]
    OUT_ERP[("lancamentos_erp.csv")]
    EST[("estado.py<br/>estado.json")]

    PORT["portal.py<br/>(Selenium)"]
    OUT_PORT1[("portal_pendencias.csv")]
    OUT_PORT2[("portal_aprovacoes.csv")]

    EMAIL["email_service.py<br/>(SMTP + XLSX)"]

    %% Conexões Principais
    ENV --> MAIN
    CLI --> MAIN
    MAIN --> LOG

    %% Ramificações do Orquestrador
    MAIN --> LOTE
    MAIN --> CAT
    MAIN --> FAT

    %% Fluxo Lote e Desktop
    LOTE --> OUT_LOTE
    LOTE --> DESK
    DESK --> OUT_DESK1
    DESK --> OUT_DESK2

    %% Fluxo Catálogo
    CAT --> OUT_CAT

    %% Fluxo Faturas, ERP, Portal e Email
    FAT --> COT
    FAT --> OUT_FAT
    OUT_FAT --> ERP

    EST --> ERP
    EST --> PORT

    ERP --> OUT_ERP
    ERP --> PORT

    PORT --> OUT_PORT1
    PORT --> OUT_PORT2
    PORT --> EMAIL
```

## 2. Pré-requisitos e instalação
* __Python__:  3.10 ou superior
* __Navegador Web__: Google Chrome ou Chromium instalado (gerenciado automaticamente pelo Selenium Manager) 
* __Ambiente Gráfico(etapada `desktop`)__: Sessão gráfica ativa (Windows, macOS ou Linux com X11/WSLg; em servudores Linux sem monitor, executar via xvfb-run)

### 1. Passo a passo de instalação
A partir da raiz do repositorio  
```bash
python -m venv .venv
source .venv/bin/activate        # Linux/macOS (no Windows PowerShell: .\.venv\Scripts\Activate.ps1)
cd robo
pip install -r requirements.txt
```
## 3. Configuração (`.env`)
Crie o arquivo robo/.env a partir do modelo robo/.env.example (nunca versione o .env real):
```bash
cp .env.example .env
```

Preencha os campos obrigátorios no robo/.env
```BOT_NAME=ContaFacilBot
RA=6326066
MAX_RETRIES=3
TIMEOUT_SEGUNDOS=5.0
MODO_PRODUCAO=false
SELENIUM_HEADLESS=false
PYAUTOGUI_PAUSE=0.5
ERP_WORKERS=3

LIMITE_ALCADA=10000.00
LIMITE_MARKETING=5000.00

PORTAL_URL=http://localhost:8000/portal/login.html
PORTAL_USUARIO=robo.contas
PORTAL_SENHA=<SENHA_DO_PORTAL>

CATALOGO_URL=http://localhost:8000/catalogo/
COTACAO_API_URL=http://localhost:8000/api/cotacao
ERP_API_URL=http://localhost:8000/api/erp/lancamentos
ERP_API_TOKEN=<TOKEN_DA_API_ERP>

SMTP_HOST=localhost
SMTP_PORT=1025
SMTP_USE_TLS=false
SMTP_USUARIO=robo@contafacil.com.br
SMTP_SENHA=senha_teste
EMAIL_REMETENTE=robo@contafacil.com.br
EMAIL_DESTINATARIO=gestor@contafacil.com.br

DIR_DADOS=
DIR_SAIDA=
DIR_ESTADO=
```
(Quando `DIR_DADOS`, `DIR_SAIDA` e `DIR_ESTADO` ficam vazios, o robô resolve automaticamente ../dados, robo/saida e robo/estado.)

## 4. Como Executar
### 4.1 Subir os sistemas-alvo (na raiz do repositório)
Em um terminal dedicado:  
```bash
python sistema/servidor.py --reset
```
(Para a etapa desktop, abra também em outro terminal:`python sistema/erp_desktop.py`.)  
### 4.2 Comandos do robô (dentro de robo/)

| Comando | Descrição | Saídas geradas |
| :--- | :--- | :--- |
| `python main.py` | Abre o menu interativo em laço (1 a 9 e 0 - Sair) | Conforme opção escolhida |
| `python main.py config` | Exibe variáveis carregadas com `type()` e segredos mascarados (`****`) | `saida/logs/robo.log` |
| `python main.py lote` | Valida e normaliza `lote_01..03.csv` com `fornecedores.xlsx` | `saida/lote_resultado.csv` |
| `python main.py desktop` | Lança pagamentos `APROVADO` no ERP Tkinter via PyAutoGUI | `saida/desktop_lancamentos.csv`, `saida/evidencias/*.png` |
| `python main.py catalogo` | Raspa o catálogo respeitando `/robots.txt` e `Crawl-delay` | `saida/catalogo.csv` |
| `python main.py faturas` | Extrai PDFs via Regex, consulta cotações em paralelo e gera Excel | `saida/relatorio_faturas.xlsx` (4 abas) |
| `python main.py erp` | Envia faturas válidas à API REST com fila e retry exponencial | `saida/lancamentos_erp.csv`, `estado/estado.json` |
| `python main.py portal` | Extrai pendências paginadas e aprova faturas dentro da alçada | `saida/portal_pendencias.csv`, `saida/portal_aprovacoes.csv` |
| `python main.py email` | Envia e-mail consolidado com `relatorio_faturas.xlsx` em anexo | Mensagem SMTP (`sistema/registros/emails/*.eml`) |
| `python main.py tudo` | Executa `lote`, `catalogo`, `faturas`, `erp`, `portal` e `email` em ordem | Todas as saídas acima |
| `python main.py tudo --limpar-estado` | Apaga `estado/estado.json` antes de iniciar o fluxo completo | Execução limpa do zero |

### 4.3 Testes Automatizados(offiline)
Com o `.venv` ativo dentro de `robo/`(não requer servidor ou ERP ativos):  
```bash
python -m pytest -v
```  
## 5. Decisões e Limitações

### 5.1 Decisões Técnicas

* **Escrita atômica com arquivo temporário (`os.replace`) e `threading.Lock` em `modules/estado.py`:**
  * **Alternativa descartada:** Salvar `estado.json` diretamente com `Path.write_text()` ou gravar apenas ao final da etapa.
  * **Justificativa:** Como `erp_api.py` executa múltiplas threads simultâneas (`ERPWorker-1..3`), gravações diretas concorrentes poderiam corromper o JSON; além disso, gravar apenas ao final impediria a retomada exata em caso de interrupção (`Ctrl+C`) no meio do processamento.

* **Consultas cambiais paralelas com `asyncio.gather` e `httpx.AsyncClient` em `modules/cotacao.py`:**
  * **Alternativa descartada:** Requisições HTTP síncronas sequenciais com `requests.get()` para `USD-BRL` e `EUR-BRL`.
  * **Justificativa:** Cada chamada à API de cotação possui latência aproximada de 1 segundo; o disparo assíncrono simultâneo reduz o tempo total pela metade (~1,1 s em vez de >2 s) e escala sem bloquear o fluxo se novas moedas forem adicionadas.

* **Fila `queue.Queue` com workers + retry seletivo (`tenacity`) apenas para HTTP `503` em `modules/erp_api.py`:**
  * **Alternativa descartada:** Aplicar retentativa genérica para qualquer código de erro HTTP ou processar em laço sequencial único.
  * **Justificativa:** Instabilidades HTTP `503` são transitórias e recuperáveis com backoff exponencial, enquanto erros HTTP `400`/`401` são definitivos (retentar apenas atrasaria a falha) e HTTP `409` indica registro já existente (tratado imediatamente como `JA_LANCADO`).

* **Navegação por teclado (`TAB` + `ENTER`) com validação de janela ativa em `modules/desktop.py`:**
  * **Alternativa descartada:** Cliques em coordenadas fixas `(x, y)` da tela ou gravação direta em `sistema/registros/erp_desktop.csv`.
  * **Justificativa:** Coordenadas absolutas falham se a janela Tkinter abrir deslocada ou em resolução distinta, e escrever diretamente no arquivo de registro violaria o requisito de automação da interface gráfica.

---

### 5.2 Limitações Conhecidas e Plano de Correção

* **Extração de PDFs restrita à camada digital de texto e aos 3 leiautes conhecidos (`modules/faturas.py`):**
  * **Limitação:** O leitor (`pypdf`) extrai texto apenas de PDFs pesquisáveis e aplica expressões regulares específicas para os três modelos atuais da ContaFacil BPO. Documentos digitalizados como imagem (`fatura_digitalizada_corrompida.pdf`) ou layouts inéditos são desviados para a aba `pendencias`.
  * **Correção planejada:** Incorporar um pipeline de OCR (`pytesseract` + `pdf2image`) como fallback quando `extract_text()` retornar vazio e externalizar padrões de extração por fornecedor em arquivos de configuração.

* **Dependência de sessão gráfica ativa e foco exclusivo em `modules/desktop.py`:**
  * **Limitação:** Por utilizar `PyAutoGUI` para simular digitação global no sistema operacional, qualquer clique acidental do operador durante a execução ou a ausência de servidor gráfico X11/WSLg em ambientes Linux headless interrompe o preenchimento da janela Tkinter.
  * **Correção planejada:** Executar o processo Linux dentro de display virtual isolado (`xvfb-run`) e, em ambientes Windows de produção, migrar para automação por árvore de controles (`pywinauto` / UI Automation), que interage diretamente com os widgets sem depender do foco global do teclado.

* **Abertura do navegador para conferência completa da tabela mesmo quando `estado.json` já possui todas as aprovações (`modules/portal.py`):**
  * **Limitação:** Embora o robô não repita o clique de aprovação para faturas já salvas em `estado.json`, ele ainda autentica e percorre todas as páginas da tabela web a cada execução para descobrir se surgiram novos títulos.
  * **Correção planejada:** Manter o modo `SELENIUM_HEADLESS=true` nas execuções agendadas e registrar um marcador da última página/data processada para interromper a paginação assim que encontrar apenas registros já consolidados.

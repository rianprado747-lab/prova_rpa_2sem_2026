# PDD — Process Definition Document: Automação de Contas a Pagar (ContaFacil BPO)

## 1. Visão Geral do Processo
O processo de Contas a Pagar da **ContaFacil BPO** consolida o recebimento de lotes de pagamento, a conferência cadastral de fornecedores, a leitura e conversão cambial de faturas em PDF, o lançamento contábil via API REST e ERP legado desktop, a aprovação de faturas dentro da alçada no portal web e o reporte executivo por e-mail.

---

## 2. Matriz de Viabilidade por Etapa

| Etapa / Módulo | Regras Claras | Dados Estruturados | Volume | Repetição | Estabilidade do Sistema | Decisão | Justificativa |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| **1. Lotes de Pagamento** (`lote.py`) | Alta | Alta (CSV `;` e XLSX) | Médio | Alta (diária/semanal) | Alta (arquivos locais) | **Automatizar** | Regras determinísticas de validação de CNPJ, normalização e alçada; ganho imediato na eliminação de digitação manual. |
| **2. Catálogo de Preços** (`catalogo.py`) | Alta | Média (HTML paginado) | Médio (27 itens / 3 págs.) | Média (periódica) | Alta (HTML estático + `robots.txt`) | **Automatizar** | Estrutura previsível com seletor CSS estável e baixa frequência de mudança; coleta respeita `Crawl-delay`. |
| **3. Leitura de Faturas PDF** (`faturas.py`) | Alta | Baixa/Média (3 leiautes PDF) | Médio/Alto | Alta (diária) | Alta (arquivos locais + API cotação) | **Automatizar com triagem** | Regex cobre os 3 leiautes conhecidos; arquivos ilegíveis ou fora do padrão são desviados para fila humana (`pendencias`). |
| **4. Lançamento API ERP** (`erp_api.py`) | Alta | Alta (JSON REST) | Médio/Alto | Alta (diária) | Média (erros HTTP 503 intermitentes) | **Automatizar com retry** | Interface REST estruturada; a instabilidade transitória é absorvida por fila produtor-consumidor e *backoff* exponencial. |
| **5. Portal de Fornecedores** (`portal.py`) | Alta | Média (tabela JS paginada + iframe) | Médio (13+ faturas/ciclo) | Alta (diária) | Média (carregamento assíncrono JS) | **Automatizar até alçada** | Fluxo repetitivo de login, paginação e aprovação; mitigado com esperas explícitas (`WebDriverWait`) e retenção humana acima da alçada. |
| **6. ERP Legado Desktop** (`desktop.py`) | Alta | Alta (CSV `APROVADO`) | Baixo/Médio (7 itens/ciclo) | Alta (diária) | Baixa/Média (GUI Tkinter sem API) | **Automatizar com validação** | Ausência de API torna a automação GUI necessária; mitigada por navegação via teclado (`TAB`), leitura do `resultado.json` e verificação visual. |
| **7. Consolidação e E-mail** (`email_resumo.py`) | Alta | Alta (CSVs + XLSX) | Baixo (1 envio/ciclo) | Alta (por execução) | Alta (SMTP padrão) | **Automatizar** | Elimina erro humano na contagem de indicadores e garante envio padronizado do relatório Excel ao gestor. |

---

## 3. Fluxos AS-IS (Manual) e TO-BE (Automatizado)

### 3.1 Fluxo AS-IS (Processo Manual Atual)
1. **Conferência de Lotes:** O analista abre cada CSV de lote no Excel, valida manualmente dígitos de CNPJ, ajusta separadores decimais e datas, consulta `fornecedores.xlsx` para verificar a categoria e separa pagamentos acima da alçada.
2. **Coleta de Catálogo:** O analista navega página a página no catálogo web copiando SKU, nome, categoria e preço promocional para planilha.
3. **Extração de Faturas PDF:** O analista abre cada PDF (nacional ou estrangeiro), digita os campos em uma planilha, consulta manualmente a cotação do dólar/euro do dia, calcula o valor em reais e anota faturas corrompidas ou vencidas.
4. **Digitação nos ERPs:** O analista redigita os dados das faturas no sistema ERP via interface e digita linha a linha os pagamentos aprovados no ERP Legado Desktop, sofrendo com quedas temporárias e risco de duplicidade.
5. **Aprovação no Portal:** O analista acessa o Portal de Fornecedores, percorre as páginas da tabela, verifica se o valor está dentro da alçada, seleciona o centro de custo correspondente à categoria, preenche a observação, confirma o alerta e copia o protocolo gerado.
6. **Fechamento e Reporte:** O analista consolida os totais de todas as planilhas em um e-mail e envia ao gestor com o relatório em anexo.

### 3.2 Fluxo TO-BE (Processo Automatizado pelo Robô)
1. **Orquestração Central (`main.py`):** Inicia *logs* rotativos (`robo/saida/logs/robo.log`), carrega configurações do `.env` e executa as etapas em sequência (`tudo`) ou sob demanda via CLI/menu.
2. **Triagem de Lotes (`modules/lote.py`):** Lê `lote_01..03.csv`, normaliza valores/datas, valida dígitos verificadores do CNPJ, cruza categoria no Excel, interrompe o lote em `ERRO_CRITICO` e grava `lote_resultado.csv`.
3. **Raspagem Ética do Catálogo (`modules/catalogo.py`):** Valida `/robots.txt`, percorre a paginação respeitando o `Crawl-delay` e gera `catalogo.csv`.
4. **Extração e Câmbio Paralelo (`modules/faturas.py` e `modules/cotacao.py`):** Extrai campos dos PDFs via Regex, separa pendências, consulta `USD-BRL` e `EUR-BRL` em paralelo via `asyncio.gather`, detecta anomalias e gera `relatorio_faturas.xlsx` (4 abas).
5. **Lançamento Concorrente no ERP (`modules/erp_api.py`):** Enfileira as faturas válidas (`queue.Queue`), processa com múltiplos *workers*, aplica *retry* exponencial em HTTP 503, grava progresso item a item em `estado.json` e exporta `lancamentos_erp.csv`.
6. **Aprovação Web (`modules/portal.py`):** Autentica no portal, extrai todas as páginas da tabela JS para `portal_pendencias.csv`, aprova via Selenium as faturas `<= LIMITE_ALCADA` (mapeando centro de custo, preenchendo o `iframe`, aceitando o `confirm` e lendo o protocolo na nova aba) e grava `portal_aprovacoes.csv`.
7. **Lançamento Desktop (`modules/desktop.py`):** Filtra os pagamentos `APROVADO` de `lote_resultado.csv`, preenche a janela Tkinter via teclado e valida o status gravado pelo sistema legado em `desktop_lancamentos.csv`.
8. **Notificação Executiva (`modules/email_resumo.py`):** Lê os artefatos de saída, monta o resumo consolidado com indicadores de todas as etapas e envia via SMTP com `relatorio_faturas.xlsx` anexado.

---

## 4. Regras de Negócio e Tratamento de Exceções

### 4.1 Decisões Autônomas do Robô
* **Normalização de Dados:** Padroniza datas (`dd/mm/aaaa`), valores monetários (`0.00`), CNPJs com máscara (`00.000.000/0000-00`) e preserva NIFs estrangeiros com 9 dígitos.
* **Aprovação Automática de Lotes:** Aprova pagamentos com CNPJ válido e cadastrado cujo valor seja `<= LIMITE_ALCADA` (padrão `R$ 10.000,00`) e, se categoria `Marketing`, `<= LIMITE_MARKETING` (padrão `R$ 5.000,00`).
* **Aprovação Automática no Portal:** Aprova faturas com valor `<= LIMITE_ALCADA`, atribuindo automaticamente o centro de custo (`Tecnologia -> CC-100`, `Limpeza -> CC-200`, `Logistica -> CC-300`, `Escritorio -> CC-400`, `Marketing -> CC-500`).
* **Conversão Cambial e Lançamento API:** Converte `USD` e `EUR` pelo `bid` oficial da API e realiza retentativas automáticas em erros transitórios (`HTTP 503` ou falha de rede).

### 4.2 Exceções Devolvidas para Análise Humana
| Etapa | Status / Classificação | Gatilho | Ação do Robô e Destino |
| :--- | :--- | :--- | :--- |
| **Lotes** | `ERRO_CRITICO` e `NAO_PROCESSADO` | Valor inválido, vazio ou `<= 0` | Interrompe o lote corrente (`break`), marca linhas subsequentes como `NAO_PROCESSADO` e devolve o lote para saneamento humano na origem. |
| **Lotes** | `REJEITADO_CADASTRO` | CNPJ com formato ou dígitos verificadores inválidos | Registra `WARNING`, não envia ao ERP desktop e devolve ao cadastro de fornecedores. |
| **Lotes** | `AUDITORIA` | Valor `> LIMITE_ALCADA` ou (`Marketing` e valor `> LIMITE_MARKETING`) | Bloqueia lançamento automático e encaminha para aprovação da supervisão financeira. |
| **Faturas PDF** | `ARQUIVO_ILEGIVEL` | PDF corrompido ou sem camada de texto | Registra na aba `pendencias` sem interromper o lote de PDFs; requer solicitação de segunda via ao fornecedor. |
| **Faturas PDF** | `CAMPO_AUSENTE:<campo>` | Ausência de número, documento, datas, valor ou e-mail | Registra na aba `pendencias` com o nome do campo faltante para digitação/conferência manual. |
| **Faturas PDF** | `FORNECEDOR_NAO_CADASTRADO` | CNPJ/NIF ausente em `fornecedores.xlsx` | Registra na aba `pendencias`; exige homologação cadastral antes do pagamento. |
| **Faturas PDF** | Anomalias (`NUMERO_DUPLICADO`, `VENCIMENTO_ANTES_EMISSAO`, `VALOR_ACIMA_ALCADA`) | Duplicidade de NF, data inconsistente ou valor `> LIMITE_ALCADA` | Mantém a fatura na aba `faturas`, mas sinaliza na aba `anomalias` para revisão do gestor. |
| **Portal Web** | `AGUARDANDO_HUMANO` | Valor da fatura `> LIMITE_ALCADA` | Não aciona o botão de aprovação no portal; registra status `AGUARDANDO_HUMANO` para deliberação do gestor. |

---

## 5. Sistemas, Credenciais e Entradas/Saídas por Etapa

| Etapa | Sistema / Alvo | Autenticação / Config (`.env`) | Entradas | Saídas |
| :--- | :--- | :--- | :--- | :--- |
| **Lotes** | Sistema de arquivos local | `LIMITE_ALCADA`, `LIMITE_MARKETING` | `dados/lotes/lote_0{1,2,3}.csv`, `dados/fornecedores.xlsx` | `robo/saida/lote_resultado.csv` |
| **Catálogo** | HTTP `COTACAO_BASE_URL/catalogo/` | `USER_AGENT` (`BOT_NAME`, `RA`) | Páginas HTML do catálogo e `/robots.txt` | `robo/saida/catalogo.csv` |
| **Faturas e Cotação** | HTTP `COTACAO_BASE_URL/api/cotacao/<MOEDA>-BRL` | `TIMEOUT_SEGUNDOS`, `LIMITE_ALCADA` | `dados/faturas/*.pdf`, `dados/fornecedores.xlsx` | `robo/saida/relatorio_faturas.xlsx` (4 abas) |
| **API ERP** | HTTP `POST ERP_API_URL` | Cabeçalho `Bearer` via `ERP_API_TOKEN` | `robo/saida/relatorio_faturas.xlsx` (aba `faturas`) | `robo/saida/lancamentos_erp.csv`, `robo/estado/estado.json` |
| **Portal Web** | Browser `PORTAL_URL` | `PORTAL_USUARIO`, `PORTAL_SENHA`, `RA` | Tabela web paginada do portal | `robo/saida/portal_pendencias.csv`, `robo/saida/portal_aprovacoes.csv`, `robo/estado/estado.json` |
| **ERP Desktop** | Janela GUI `"ERP Legado - Contas a Pagar"` | Não utiliza credenciais | `robo/saida/lote_resultado.csv` (`status == APROVADO`) | `robo/saida/desktop_lancamentos.csv` |
| **E-mail** | Servidor SMTP `SMTP_HOST:SMTP_PORT` | `SMTP_USUARIO`, `SMTP_SENHA`, `SMTP_USE_TLS`, `EMAIL_REMETENTE`, `EMAIL_DESTINATARIO` | CSVs de saída e `relatorio_faturas.xlsx` | E-mail multipart enviado com anexo Excel |

---

## 6. Controles, Governança e Gestão de Riscos

### 6.1 Limite de Alçada e Governança
* **Definição:** Os parâmetros `LIMITE_ALCADA` (padrão `R$ 10.000,00`) e `LIMITE_MARKETING` (padrão `R$ 5.000,00`) são definidos pela **Gestão Financeira / Diretoria da ContaFacil BPO** conforme a política de aprovação corporativa.
* **Controle:** Os valores são externalizados em variáveis de ambiente (`.env`), impedindo alteração acidental no código-fonte. Qualquer alteração de alçada exige solicitação formal registrada e auditoria posterior nos *logs* de execução.

### 6.2 Segregação de Funções (SoD — *Segregation of Duties*)
* **Cenário Atual:** No fluxo automatizado, o mesmo robô (operando sob credenciais de serviço próprias) realiza tanto o **lançamento de faturas no ERP** (`erp_api.py` / `desktop.py`) quanto a **aprovação de faturas no Portal de Fornecedores** (`portal.py`) até o limite de alçada.
* **Risco Identificado:** Concentrar criação/lançamento e aprovação em uma única identidade automatizada viola o princípio de segregação de funções. Caso ocorra comprometimento de credenciais, falha de configuração da alçada ou manipulação de arquivos de entrada, uma despesa indevida ou duplicada pode ser lançada e autoaprovada sem revisão independente.
* **Recomendações à Empresa:**
  1. **Separação de Identidades:** Criar contas de serviço distintas e com privilégios mínimos para cada etapa (uma credencial exclusiva para ingestão no ERP e outra restrita à aprovação no portal).
  2. **Pré-conciliação Obrigatória:** Permitir aprovação automática pelo robô apenas quando a fatura estiver vinculada a um Pedido de Compra (*Purchase Order*) previamente aprovado por um gestor humano.
  3. **Auditoria por Amostragem e Trilha Imutável:** Manter revisão humana obrigatória para 100% dos itens acima de `LIMITE_ALCADA` (`AUDITORIA` / `AGUARDANDO_HUMANO`) e auditoria periódica por amostragem nas aprovações automáticas.

### 6.3 Duplicidade entre Execuções e Interrupção no Meio do Fluxo
* **Persistência Incremental Atômica:** O módulo `modules/estado.py` grava o progresso em `robo/estado/estado.json` imediatamente após cada item concluído, utilizando escrita em arquivo temporário seguida de substituição atômica (`os.replace`) protegida por `threading.Lock`.
* **Comportamento em Interrupção (`Ctrl+C` ou queda de rede):** Se o robô for interrompido no meio de `erp` ou `portal`, os itens já concluídos permanecem salvos. Ao reiniciar sem `--limpar-estado`, o robô pula os itens concluídos e retoma exatamente do próximo item pendente.
* **Comportamento em Reexecução Completa:** No `erp`, faturas já registradas retornam `JA_LANCADO` com `tentativas=0` e zero requisições HTTP. No `portal`, faturas já aprovadas mantêm o `centro_custo` e o `protocolo` originais sem reabrir a tela de aprovação. A flag `--limpar-estado` apaga `estado.json` apenas quando uma execução limpa desde o zero é explicitamente solicitada.

### 6.4 Divergência entre `estado.json` e o Sistema Alvo
Podem ocorrer dois cenários de dessincronização entre o arquivo local `robo/estado/estado.json` e o estado real do ERP ou Portal:
1. **Sistema alvo registrou a operação, mas o robô caiu antes de gravar `estado.json`:**
   * *Efeito:* Na retomada, o robô tentará processar novamente apenas aquele último item em voo.
   * *Tratamento:* No ERP, a API identifica a duplicidade e devolve `HTTP 409 Conflict`; o robô trata `409` como sucesso (`JA_LANCADO`) e atualiza `estado.json`, reconciliando os dois lados automaticamente. No Portal, o servidor registra a tentativa duplicada no log de auditoria, devendo-se evitar reenvio manual do mesmo protocolo.
2. **`estado.json` indica concluído (`LANCADO` / `APROVADA`), mas o sistema alvo não possui o registro** (ex.: *rollback* de banco de dados ou reinicialização do servidor com `--reset` sem limpar o estado do robô):
   * *Efeito:* O robô confiará no cache local (`estado.json`) e marcará o item como `JA_LANCADO` (sem `POST`) ou reaproveitará o protocolo antigo, deixando o sistema alvo desfalcado.
   * *Tratamento e Reconciliação:* Antes de reexecutar após qualquer restauração ou *reset* dos sistemas alvo, o operador deve executar o robô com `--limpar-estado` (ou remover a chave divergente do `estado.json`) e conferir a conciliação cruzando os identificadores (`id_erp` e `protocolo`) dos CSVs de saída contra os registros oficiais do ERP e do Portal.
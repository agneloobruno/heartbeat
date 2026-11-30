# DHM — Distributed Heartbeat Monitor

Este projeto foi desenvolvido na disciplina de Sistemas Distribuídos da UFMT
para estudar detecção de falhas. A ideia é simples: cada agente envia um
heartbeat de tempos em tempos e o monitor registra quando recebeu o último. Se
um nó ficar 6 segundos sem dar sinal, ele passa a ser considerado suspeito.

É importante falar em suspeita, e não em certeza de falha. O processo pode ter
parado, mas também pode estar lento ou sem acesso à rede. Na prática, o monitor
não consegue diferenciar essas situações olhando apenas para os heartbeats.

## Como o projeto ficou organizado

```text
agent-1 ─┐
agent-2 ─┼── heartbeat ──> monitor FastAPI ──> Uptime Kuma
agent-3 ─┘                       │
                                └──> Prometheus ──> Grafana

cAdvisor ── métricas dos containers ──> Prometheus
```

Usei três ferramentas para visualização e coleta, cada uma com uma
responsabilidade:

- **Uptime Kuma:** tela principal para acompanhar se os nós estão online.
- **Prometheus:** coleta e armazena as métricas.
- **Grafana:** mostra CPU, memória, rede, latência e outras métricas do ambiente.

O detector de falhas continua no código Python. O Kuma não decide quando um nó
falhou; ele apenas recebe do monitor os estados `up` e `down`. Fiz dessa forma
para não perder o objetivo principal do trabalho, que é implementar heartbeat e
timeout.

Os valores padrão são:

- heartbeat a cada 2 segundos;
- timeout de 6 segundos;
- verificação dos nós a cada 1 segundo;
- coleta do Prometheus a cada 5 segundos.

## Tecnologias

- Python 3.12
- FastAPI e Uvicorn
- Docker e Docker Compose
- Uptime Kuma
- Prometheus
- Grafana
- cAdvisor
- Unittest

## Rodando o projeto

O Docker Desktop precisa estar aberto. Depois, no PowerShell:

```powershell
Copy-Item .env.example .env
docker compose up --build -d
docker compose ps
```

Na primeira execução, os serviços podem demorar um pouco para baixar as imagens
e preparar os volumes.

### Configuração do Uptime Kuma

Abra <http://localhost:3001> e crie o usuário administrador. Depois crie três
monitores do tipo **Push**, com os nomes:

- `node-1`
- `node-2`
- `node-3`

O Kuma vai gerar uma URL diferente para cada monitor. Copie as três URLs e cole
no arquivo `.env`:

```dotenv
KUMA_PUSH_NODE_1_URL=http://localhost:3001/api/push/token-do-node-1?status=up&msg=OK&ping=
KUMA_PUSH_NODE_2_URL=http://localhost:3001/api/push/token-do-node-2?status=up&msg=OK&ping=
KUMA_PUSH_NODE_3_URL=http://localhost:3001/api/push/token-do-node-3?status=up&msg=OK&ping=
```

As URLs podem ser coladas exatamente como aparecem no Kuma. O monitor troca o
endereço para a rede interna do Docker e remove os parâmetros de exemplo.

Depois de salvar o arquivo, recrie o monitor:

```powershell
docker compose up -d --force-recreate monitor
```

Em alguns segundos os três nós devem aparecer online no Kuma.

### Grafana e Prometheus

O Grafana fica em <http://localhost:3000>. Por padrão, o usuário e a senha são
`admin`. O dashboard já é carregado automaticamente em:

```text
Dashboards
└── Distributed Heartbeat Monitor
    └── DHM · Ambiente e desempenho
```

O Prometheus fica em <http://localhost:9090>. Não é necessário cadastrar os
alvos manualmente; eles já estão definidos em
`observability/prometheus/prometheus.yml`.

Algumas consultas úteis:

```promql
dhm_node_online
dhm_heartbeat_age_seconds
sum by (node_id) (rate(dhm_heartbeats_total[1m]))
```

O valor de `dhm_node_online` é `1` para um nó online e `0` para um nó
suspeito.

## Endereços

| Serviço | Endereço |
|---|---|
| Uptime Kuma | <http://localhost:3001> |
| Grafana | <http://localhost:3000> |
| Prometheus | <http://localhost:9090> |
| Swagger | <http://localhost:8000/docs> |
| Métricas do monitor | <http://localhost:8000/metrics> |

O endereço <http://localhost:8000> redireciona para o Kuma. Mantive o primeiro
dashboard feito no projeto em <http://localhost:8000/legacy-dashboard> para
comparação.

## Testando uma falha

Para parar o segundo agente:

```powershell
docker compose stop agent-2
```

Depois de aproximadamente 6 segundos, o `node-2` deve ficar como suspeito no
monitor e offline no Kuma. Os outros dois agentes continuam funcionando.

Para iniciar o agente novamente:

```powershell
docker compose start agent-2
```

Também dá para simular um processo travado:

```powershell
docker compose pause agent-3
docker compose unpause agent-3
```

## API

| Método | Endpoint | Uso |
|---|---|---|
| `POST` | `/heartbeat` | Recebe o identificador de um nó |
| `GET` | `/nodes` | Lista os nós e seus estados |
| `GET` | `/nodes/{node_id}/health` | Retorna 200, 503 ou 404 |
| `GET` | `/events` | Mostra as mudanças de estado |
| `GET` | `/health` | Verifica se a API está funcionando |
| `GET` | `/metrics` | Expõe as métricas para o Prometheus |
| `GET` | `/docs` | Abre a documentação Swagger |

Exemplo de heartbeat:

```json
{
  "node_id": "node-1"
}
```

## Testes automatizados

Com o ambiente virtual ativo:

```powershell
python -m unittest discover -s tests -v
```

Os testes verificam timeout, recuperação, independência dos nós, validação da
API e integração com as URLs do Kuma. Atualmente são 13 testes.

## Estrutura das pastas

```text
agent/                  agente que envia os heartbeats
monitor/                API, detector e integração com o Kuma
tests/                  testes automatizados
observability/
  prometheus/           configuração da coleta
  grafana/              datasource e dashboard
compose.yaml            serviços usados no projeto
Dockerfile              imagem do monitor e dos agentes
```

## Decisões e limitações

O cálculo do timeout usa `time.monotonic()`, porque mudanças no relógio do
sistema não devem alterar a medição do intervalo. Também usei um lock para que o
recebimento de heartbeats e a verificação de timeout não modifiquem os mesmos
dados ao mesmo tempo.

O estado do detector fica em memória. Se o monitor for reiniciado, ele aprende
o estado dos nós novamente conforme recebe os próximos heartbeats. O próprio
monitor também é um ponto único de falha.

O cAdvisor mostra os containers e a máquina Linux usada pelo Docker Desktop.
Isso não representa todos os recursos do Windows. Para acompanhar o host
Windows por completo, seria necessário adicionar o Windows Exporter.

Como próximas etapas, faria sentido persistir os eventos, adicionar
autenticação entre os agentes e o monitor e trabalhar com mais de uma instância
do monitor.

## Encerrando

```powershell
docker compose down
```

Esse comando mantém os dados do Kuma, do Prometheus e do Grafana nos volumes.
O comando `docker compose down -v` também apaga esses dados, então deve ser
usado somente quando a intenção for começar do zero.

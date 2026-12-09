# Sistema de Estacionamento com Docker, Flask e PostgreSQL

Projeto containerizado com **dois containers** orquestrados via Docker Compose:

1. **`web` (`estacionamento-web`)**: Aplicação web em Python **Flask** para registrar entradas de veículos por placa, atualizar, retirar, excluir e gerar códigos aleatórios com **QR Code** para retirada.
2. **`db` (`estacionamento-db`)**: Banco de dados relacional **PostgreSQL 16** com persistência em volume (`db-data`) e duas tabelas relacionadas (`veiculos` 1:N `historico_eventos`).

## Funcionalidades

- **Adicionar veículo (Salvar)**: Valida/normaliza a placa, salva no PostgreSQL e gera automaticamente um código aleatório único (ex.: `EST-A9F3K2`) + **QR Code** em PNG para retirada.
- **Atualizar veículo**: Edição de placa, modelo, cor e status (`estacionado` / `retirado`).
- **Excluir veículo**: Remove o registro do banco de dados (com remoção em cascata do histórico relacionado).
- **Retirada via Código ou QR Code**: Ao escanear o QR Code ou digitar o código na interface, abre a tela de validação `/retirar/<codigo>` para confirmar a saída.

## Estrutura do Projeto

- `app.py` — Aplicação Flask, modelos relacionais SQLAlchemy (`Veiculo`, `HistoricoEvento`) e geração de QR Code.
- `templates/index.html` — Interface web principal (entrada, busca, tabela, modais de QR Code e edição, histórico).
- `templates/retirar.html` — Tela de confirmação de retirada acessada pelo QR Code.
- `static/style.css` — Estilos da interface.
- `Dockerfile` — Imagem Python 3.12-slim para o container Flask.
- `docker-compose.yml` — Orquestração dos containers `web` e `db`, rede `estacionamento-net` e volume `db-data`.
- `requirements.txt` — Dependências Python (`Flask`, `Flask-SQLAlchemy`, `SQLAlchemy`, `psycopg2-binary`, `qrcode[pil]`).

## Como executar com Docker Compose

Na raiz do projeto:

```bash
docker compose up --build -d
```

Depois, acesse no navegador:

- Aplicação web: `http://localhost:5000`
- Healthcheck: `http://localhost:5000/health`

Para ver os logs dos containers:

```bash
docker compose logs -f
```

Para parar os containers (mantendo os dados no volume `db-data`):

```bash
docker compose down
```

Para parar e apagar também o volume do banco de dados:

```bash
docker compose down -v
```

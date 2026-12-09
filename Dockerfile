# Usa uma imagem base do Python 3.12 slim para criar um ambiente leve
FROM docker.io/library/python:3.12-slim

# Evita arquivos .pyc e garante logs imediatos no terminal do Docker
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# Define o diretório de trabalho dentro do contêiner
WORKDIR /app

# Instala as dependências do projeto
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copia os arquivos da aplicação para o contêiner
COPY . .

# Expõe a porta 5000 da aplicação Flask
EXPOSE 5000

# Inicia a aplicação Flask
CMD ["python", "app.py"]

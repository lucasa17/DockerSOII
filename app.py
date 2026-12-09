import base64
import io
import os
import re
import secrets
import time
from datetime import datetime, timedelta, timezone

import qrcode
from flask import Flask, Response, flash, jsonify, redirect, render_template, request, url_for
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import text

BRT = timezone(timedelta(hours=-3))
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def utc_now_naive() -> datetime:
    """Retorna o timestamp UTC atual sem tzinfo para compatibilidade uniforme."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def resolver_database_uri() -> str:
    """Resolve a URI do banco relacional (PostgreSQL no Docker ou SQLite local)."""
    uri = os.environ.get("DATABASE_URL", "sqlite:///estacionamento_local.db")
    if uri.startswith("postgres://"):
        uri = uri.replace("postgres://", "postgresql://", 1)
    return uri


app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-secret-key-estacionamento")
app.config["SQLALCHEMY_DATABASE_URI"] = resolver_database_uri()
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db = SQLAlchemy(app)


class Veiculo(db.Model):
    """Representa um veículo registrado no estacionamento."""

    __tablename__ = "veiculos"

    id = db.Column(db.Integer, primary_key=True)
    placa = db.Column(db.String(10), nullable=False, index=True)
    modelo = db.Column(db.String(80), nullable=True)
    cor = db.Column(db.String(40), nullable=True)
    codigo_retirada = db.Column(db.String(16), unique=True, nullable=False, index=True)
    status = db.Column(db.String(20), nullable=False, default="estacionado")
    entrada_em = db.Column(db.DateTime, nullable=False, default=utc_now_naive)
    atualizado_em = db.Column(
        db.DateTime, nullable=False, default=utc_now_naive, onupdate=utc_now_naive
    )
    retirado_em = db.Column(db.DateTime, nullable=True)

    eventos = db.relationship(
        "HistoricoEvento",
        back_populates="veiculo",
        cascade="all, delete-orphan",
        order_by="HistoricoEvento.criado_em.desc()",
    )


class HistoricoEvento(db.Model):
    """Registra eventos relacionados a cada veículo (tabela relacional 1:N)."""

    __tablename__ = "historico_eventos"

    id = db.Column(db.Integer, primary_key=True)
    veiculo_id = db.Column(
        db.Integer, db.ForeignKey("veiculos.id", ondelete="CASCADE"), nullable=False, index=True
    )
    tipo_evento = db.Column(db.String(20), nullable=False)
    descricao = db.Column(db.String(255), nullable=False)
    criado_em = db.Column(db.DateTime, nullable=False, default=utc_now_naive)

    veiculo = db.relationship("Veiculo", back_populates="eventos")


@app.template_filter("format_brt")
def format_brt(dt: datetime | None) -> str:
    """Formata um datetime UTC para o horário de Brasília (UTC-3)."""
    if dt is None:
        return "—"
    dt_utc = dt.replace(tzinfo=timezone.utc)
    return dt_utc.astimezone(BRT).strftime("%d/%m/%Y %H:%M:%S")


def normalizar_placa(placa_bruta: str) -> str:
    """Remove caracteres especiais e converte a placa para maiúsculas."""
    return re.sub(r"[^A-Z0-9]", "", (placa_bruta or "").upper())


def placa_valida(placa: str) -> bool:
    """Valida se a placa possui entre 5 e 8 caracteres alfanuméricos."""
    return bool(re.fullmatch(r"[A-Z0-9]{5,8}", placa))


def gerar_codigo_unico() -> str:
    """Gera um código aleatório único para retirada do veículo."""
    while True:
        sufixo = "".join(secrets.choice(CODE_ALPHABET) for _ in range(6))
        codigo = f"EST-{sufixo}"
        if not Veiculo.query.filter_by(codigo_retirada=codigo).first():
            return codigo


def gerar_qr_code_bytes(conteudo: str) -> bytes:
    """Gera uma imagem PNG de QR Code em memória para o conteúdo informado."""
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=8,
        border=3,
    )
    qr.add_data(conteudo)
    qr.make(fit=True)
    imagem = qr.make_image(fill_color="#0f172a", back_color="#ffffff")
    buffer = io.BytesIO()
    imagem.save(buffer, format="PNG")
    return buffer.getvalue()


def gerar_qr_code_data_uri(conteudo: str) -> str:
    """Retorna um data URI PNG base64 pronto para renderização em tags <img>."""
    encoded = base64.b64encode(gerar_qr_code_bytes(conteudo)).decode("ascii")
    return f"data:image/png;base64,{encoded}"


def url_retirada_veiculo(codigo: str) -> str:
    """Monta a URL de retirada codificada no QR Code."""
    return url_for("retirar_por_codigo", codigo=codigo, _external=True)


def registrar_evento(veiculo: Veiculo, tipo: str, descricao: str) -> None:
    """Adiciona um evento na tabela relacional de histórico."""
    evento = HistoricoEvento(veiculo=veiculo, tipo_evento=tipo, descricao=descricao)
    db.session.add(evento)


def inicializar_banco(tentativas: int = 10, intervalo_segundos: float = 2.0) -> None:
    """Inicializa as tabelas no banco relacional com retentativa para startup em container."""
    for tentativa in range(1, tentativas + 1):
        try:
            with app.app_context():
                db.create_all()
            return
        except Exception as exc:
            if tentativa == tentativas:
                raise exc
            print(f"Aguardando banco de dados ({tentativa}/{tentativas}): {exc}")
            time.sleep(intervalo_segundos)


@app.route("/")
def index():
    """Página principal com formulário de entrada, listagem e gerenciamento."""
    busca = normalizar_placa(request.args.get("busca", ""))
    filtro_status = request.args.get("status", "todos")
    novo_id = request.args.get("novo_id", type=int)

    query = Veiculo.query
    if filtro_status in {"estacionado", "retirado"}:
        query = query.filter(Veiculo.status == filtro_status)
    if busca:
        padrao = f"%{busca}%"
        query = query.filter(
            db.or_(
                Veiculo.placa.ilike(padrao),
                Veiculo.codigo_retirada.ilike(padrao),
            )
        )

    veiculos = query.order_by(Veiculo.entrada_em.desc()).all()

    veiculo_destaque = db.session.get(Veiculo, novo_id) if novo_id else None
    qr_destaque = (
        gerar_qr_code_data_uri(url_retirada_veiculo(veiculo_destaque.codigo_retirada))
        if veiculo_destaque
        else None
    )

    qr_por_id = {
        v.id: gerar_qr_code_data_uri(url_retirada_veiculo(v.codigo_retirada))
        for v in veiculos
    }

    total_estacionados = Veiculo.query.filter_by(status="estacionado").count()
    total_retirados = Veiculo.query.filter_by(status="retirado").count()
    total_geral = Veiculo.query.count()
    eventos_recentes = (
        HistoricoEvento.query.order_by(HistoricoEvento.criado_em.desc()).limit(10).all()
    )

    return render_template(
        "index.html",
        veiculos=veiculos,
        qr_por_id=qr_por_id,
        veiculo_destaque=veiculo_destaque,
        qr_destaque=qr_destaque,
        busca=request.args.get("busca", ""),
        filtro_status=filtro_status,
        total_estacionados=total_estacionados,
        total_retirados=total_retirados,
        total_geral=total_geral,
        eventos_recentes=eventos_recentes,
        usando_postgres=app.config["SQLALCHEMY_DATABASE_URI"].startswith("postgresql"),
    )


@app.route("/veiculos", methods=["POST"])
def criar_veiculo():
    """Salva um novo carro no banco e gera código aleatório com QR Code."""
    placa = normalizar_placa(request.form.get("placa", ""))
    modelo = (request.form.get("modelo") or "").strip() or None
    cor = (request.form.get("cor") or "").strip() or None

    if not placa_valida(placa):
        flash("Placa inválida. Informe entre 5 e 8 letras/números (ex: ABC1D23).", "error")
        return redirect(url_for("index"))

    existente = Veiculo.query.filter_by(placa=placa, status="estacionado").first()
    if existente:
        flash(
            f"O veículo {placa} já está estacionado com o código {existente.codigo_retirada}.",
            "warning",
        )
        return redirect(url_for("index", novo_id=existente.id))

    codigo = gerar_codigo_unico()
    veiculo = Veiculo(
        placa=placa,
        modelo=modelo,
        cor=cor,
        codigo_retirada=codigo,
        status="estacionado",
    )
    db.session.add(veiculo)
    registrar_evento(
        veiculo,
        "ENTRADA",
        f"Veículo {placa} registrado no estacionamento. Código gerado: {codigo}.",
    )
    db.session.commit()

    flash(f"Veículo {placa} salvo com sucesso! Código de retirada: {codigo}", "success")
    return redirect(url_for("index", novo_id=veiculo.id))


@app.route("/veiculos/<int:veiculo_id>/atualizar", methods=["POST"])
def atualizar_veiculo(veiculo_id: int):
    """Atualiza os dados ou status de um veículo cadastrado."""
    veiculo = db.get_or_404(Veiculo, veiculo_id)

    nova_placa = normalizar_placa(request.form.get("placa", ""))
    novo_modelo = (request.form.get("modelo") or "").strip() or None
    nova_cor = (request.form.get("cor") or "").strip() or None
    novo_status = request.form.get("status", veiculo.status)

    if not placa_valida(nova_placa):
        flash("Placa inválida na atualização. Use de 5 a 8 caracteres alfanuméricos.", "error")
        return redirect(url_for("index"))

    if novo_status not in {"estacionado", "retirado"}:
        flash("Status inválido.", "error")
        return redirect(url_for("index"))

    if novo_status == "estacionado":
        conflito = Veiculo.query.filter(
            Veiculo.placa == nova_placa,
            Veiculo.status == "estacionado",
            Veiculo.id != veiculo.id,
        ).first()
        if conflito:
            flash(
                f"Já existe outro registro estacionado com a placa {nova_placa} ({conflito.codigo_retirada}).",
                "warning",
            )
            return redirect(url_for("index"))

    veiculo.placa = nova_placa
    veiculo.modelo = novo_modelo
    veiculo.cor = nova_cor

    if novo_status == "retirado" and veiculo.status != "retirado":
        veiculo.retirado_em = utc_now_naive()
    elif novo_status == "estacionado":
        veiculo.retirado_em = None

    veiculo.status = novo_status
    registrar_evento(
        veiculo,
        "ATUALIZACAO",
        f"Dados atualizados para placa {nova_placa} (status: {novo_status}).",
    )
    db.session.commit()

    flash(f"Veículo {veiculo.placa} atualizado com sucesso!", "success")
    return redirect(url_for("index"))


@app.route("/veiculos/<int:veiculo_id>/retirar", methods=["POST"])
def retirar_veiculo(veiculo_id: int):
    """Marca um veículo como retirado do estacionamento."""
    veiculo = db.get_or_404(Veiculo, veiculo_id)
    if veiculo.status == "retirado":
        flash(f"Veículo {veiculo.placa} já havia sido retirado.", "warning")
        return redirect(url_for("index"))

    veiculo.status = "retirado"
    veiculo.retirado_em = utc_now_naive()
    registrar_evento(
        veiculo,
        "RETIRADA",
        f"Retirada confirmada via código {veiculo.codigo_retirada}.",
    )
    db.session.commit()

    flash(f"Retirada do veículo {veiculo.placa} confirmada!", "success")
    return redirect(url_for("index"))


@app.route("/retirar", methods=["POST"])
def buscar_para_retirada():
    """Recebe um código digitado na interface e redireciona para a tela de retirada."""
    codigo = (request.form.get("codigo") or "").strip().upper()
    if not codigo:
        flash("Informe o código de retirada.", "error")
        return redirect(url_for("index"))
    return redirect(url_for("retirar_por_codigo", codigo=codigo))


@app.route("/retirar/<codigo>", methods=["GET", "POST"])
def retirar_por_codigo(codigo: str):
    """Página aberta pelo QR Code ou código para validar e confirmar a retirada."""
    codigo_norm = codigo.strip().upper()
    veiculo = Veiculo.query.filter_by(codigo_retirada=codigo_norm).first()

    if veiculo is None:
        flash(f"Código de retirada '{codigo_norm}' não encontrado.", "error")
        return redirect(url_for("index"))

    if request.method == "POST":
        if veiculo.status == "retirado":
            flash(f"O veículo {veiculo.placa} já foi retirado anteriormente.", "warning")
        else:
            veiculo.status = "retirado"
            veiculo.retirado_em = utc_now_naive()
            registrar_evento(
                veiculo,
                "RETIRADA",
                f"Retirada confirmada via QR Code / código {veiculo.codigo_retirada}.",
            )
            db.session.commit()
            flash(f"Retirada do veículo {veiculo.placa} confirmada com sucesso!", "success")
        return redirect(url_for("retirar_por_codigo", codigo=veiculo.codigo_retirada))

    qr_uri = gerar_qr_code_data_uri(url_retirada_veiculo(veiculo.codigo_retirada))
    return render_template("retirar.html", veiculo=veiculo, qr_uri=qr_uri)


@app.route("/veiculos/<int:veiculo_id>/excluir", methods=["POST"])
def excluir_veiculo(veiculo_id: int):
    """Exclui o veículo (e seu histórico em cascata) do banco relacional."""
    veiculo = db.get_or_404(Veiculo, veiculo_id)
    placa = veiculo.placa
    db.session.delete(veiculo)
    db.session.commit()

    flash(f"Veículo {placa} excluído do banco de dados.", "success")
    return redirect(url_for("index"))


@app.route("/veiculos/<int:veiculo_id>/qrcode.png")
def baixar_qrcode(veiculo_id: int):
    """Retorna a imagem PNG do QR Code de retirada do veículo."""
    veiculo = db.get_or_404(Veiculo, veiculo_id)
    png_bytes = gerar_qr_code_bytes(url_retirada_veiculo(veiculo.codigo_retirada))
    headers = {}
    if request.args.get("download") == "1":
        headers["Content-Disposition"] = (
            f'attachment; filename="qrcode-{veiculo.placa}-{veiculo.codigo_retirada}.png"'
        )
    return Response(png_bytes, mimetype="image/png", headers=headers)


@app.route("/health")
def health():
    """Endpoint de verificação de saúde da aplicação e conexão com o banco."""
    db.session.execute(text("SELECT 1"))
    return jsonify({"status": "ok", "database": "connected"})


if __name__ == "__main__":
    inicializar_banco()
    app.run(host="0.0.0.0", port=5000)

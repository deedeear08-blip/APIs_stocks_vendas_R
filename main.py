from datetime import datetime, timedelta, timezone
import os

import jwt
from jwt.exceptions import InvalidTokenError
from pwdlib import PasswordHash

from fastapi import FastAPI, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session, selectinload
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

import models
import schemas
from database import Base, engine, obter_bd


# CONFIGURAÇÃO
SECRET_KEY = os.environ.get(
    "STOCK_SECRET_KEY",
    "chave-temporaria-trocar-antes-de-usar-em-producao"
)
ALGORITHM = "HS256"
TOKEN_MINUTOS = 60

password_hash = PasswordHash.recommended()
oauth2_scheme = OAuth2PasswordBearer(
    tokenUrl="/auth/login"
)

app = FastAPI(
    title="API de Stock e Vendas",
    description="API para gestão de produtos, stock, clientes e vendas.",
    version="1.0.0"
)


# CRIAR TABELAS
Base.metadata.create_all(bind=engine)


# COMPATIBILIDADE COM BASE DE DADOS ANTIGA
with engine.begin() as conn:
    colunas = {
        coluna["name"]
        for coluna in __import__("sqlalchemy").inspect(
            engine
        ).get_columns("produtos")
    }

    if "categoria_id" not in colunas:
        conn.exec_driver_sql(
            "ALTER TABLE produtos ADD COLUMN categoria_id INTEGER"
        )


def erro_http(codigo, mensagem):
    return HTTPException(
        status_code=codigo,
        detail=mensagem
    )


def utilizador_actual(
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(obter_bd)
):
    erro = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Sessão inválida ou expirada.",
        headers={"WWW-Authenticate": "Bearer"}
    )

    try:
        payload = jwt.decode(
            token,
            SECRET_KEY,
            algorithms=[ALGORITHM]
        )
        utilizador_id = int(payload.get("sub"))
    except (InvalidTokenError, TypeError, ValueError):
        raise erro

    utilizador = db.query(models.Utilizador).filter(
        models.Utilizador.id == utilizador_id
    ).first()

    if utilizador is None:
        raise erro

    return utilizador


def exigir_admin(
    utilizador=Depends(utilizador_actual)
):
    if utilizador.papel != "admin":
        raise HTTPException(
            status_code=403,
            detail="Apenas o administrador pode executar esta operação."
        )
    return utilizador


def criar_token(utilizador):
    agora = datetime.now(timezone.utc)
    dados = {
        "sub": str(utilizador.id),
        "exp": agora + timedelta(minutes=TOKEN_MINUTOS)
    }

    return jwt.encode(
        dados,
        SECRET_KEY,
        algorithm=ALGORITHM
    )


# PÁGINA INICIAL
@app.get("/")
def inicio():
    return {
        "mensagem": "API de Stock e Vendas activa.",
        "documentacao": "/docs",
        "versao": "1.0.0"
    }


@app.get("/saude")
def verificar_saude():
    return {"estado": "activo"}


# AUTENTICAÇÃO
@app.post(
    "/auth/registar",
    response_model=schemas.UtilizadorResposta,
    status_code=201
)
def registar(
    dados: schemas.UtilizadorCriar,
    db: Session = Depends(obter_bd)
):
    email = dados.email.lower()

    existente = db.query(models.Utilizador).filter(
        models.Utilizador.email == email
    ).first()

    if existente:
        raise erro_http(409, "Este email já está registado.")

    primeiro = db.query(models.Utilizador).count() == 0

    utilizador = models.Utilizador(
        nome=dados.nome,
        email=email,
        senha_hash=password_hash.hash(dados.senha),
        papel="admin" if primeiro else "operador"
    )

    db.add(utilizador)

    try:
        db.commit()
        db.refresh(utilizador)
    except IntegrityError:
        db.rollback()
        raise erro_http(409, "Não foi possível registar este email.")

    return utilizador


@app.post("/auth/login", response_model=schemas.TokenResposta)
def login(
    dados: schemas.UtilizadorLogin,
    db: Session = Depends(obter_bd)
):
    utilizador = db.query(models.Utilizador).filter(
        models.Utilizador.email == dados.email.lower()
    ).first()

    if (
        utilizador is None
        or not password_hash.verify(
            dados.senha,
            utilizador.senha_hash
        )
    ):
        raise HTTPException(
            status_code=401,
            detail="Email ou senha incorrectos.",
            headers={"WWW-Authenticate": "Bearer"}
        )

    return {
        "access_token": criar_token(utilizador),
        "token_type": "bearer"
    }


@app.get("/auth/me", response_model=schemas.UtilizadorResposta)
def meu_perfil(
    utilizador=Depends(utilizador_actual)
):
    return utilizador


# CATEGORIAS
@app.post(
    "/categorias",
    response_model=schemas.CategoriaResposta,
    status_code=201
)
def criar_categoria(
    dados: schemas.CategoriaCriar,
    db: Session = Depends(obter_bd),
    utilizador=Depends(utilizador_actual)
):
    categoria = models.Categoria(nome=dados.nome.strip())
    db.add(categoria)

    try:
        db.commit()
        db.refresh(categoria)
    except IntegrityError:
        db.rollback()
        raise erro_http(409, "Esta categoria já existe.")

    return categoria


@app.get(
    "/categorias",
    response_model=list[schemas.CategoriaResposta]
)
def listar_categorias(
    db: Session = Depends(obter_bd),
    utilizador=Depends(utilizador_actual)
):
    return db.query(models.Categoria).order_by(
        models.Categoria.nome
    ).all()


@app.delete("/categorias/{categoria_id}", status_code=204)
def eliminar_categoria(
    categoria_id: int,
    db: Session = Depends(obter_bd),
    utilizador=Depends(exigir_admin)
):
    categoria = db.get(models.Categoria, categoria_id)

    if categoria is None:
        raise erro_http(404, "Categoria não encontrada.")

    tem_produtos = db.query(models.Produto).filter(
        models.Produto.categoria_id == categoria_id
    ).first()

    if tem_produtos:
        raise erro_http(
            409,
            "Não é possível eliminar uma categoria que tenha produtos."
        )

    db.delete(categoria)
    db.commit()


# PRODUTOS
@app.post(
    "/produtos",
    response_model=schemas.ProdutoResposta,
    status_code=201
)
def criar_produto(
    dados: schemas.ProdutoCriar,
    db: Session = Depends(obter_bd),
    utilizador=Depends(utilizador_actual)
):
    if dados.categoria_id is not None:
        categoria = db.get(models.Categoria, dados.categoria_id)
        if categoria is None:
            raise erro_http(404, "Categoria não encontrada.")

    produto = models.Produto(**dados.model_dump())
    db.add(produto)

    try:
        db.commit()
        db.refresh(produto)
    except IntegrityError:
        db.rollback()
        raise erro_http(409, "O código do produto já existe.")

    return produto


@app.get(
    "/produtos",
    response_model=list[schemas.ProdutoResposta]
)
def listar_produtos(
    pesquisa: str | None = None,
    stock_baixo: bool = False,
    db: Session = Depends(obter_bd),
    utilizador=Depends(utilizador_actual)
):
    consulta = db.query(models.Produto)

    if pesquisa:
        consulta = consulta.filter(
            (models.Produto.nome.ilike(f"%{pesquisa}%"))
            | (models.Produto.codigo.ilike(f"%{pesquisa}%"))
        )

    if stock_baixo:
        consulta = consulta.filter(
            models.Produto.quantidade <= models.Produto.stock_minimo
        )

    return consulta.order_by(models.Produto.id.desc()).all()


@app.get(
    "/produtos/{produto_id}",
    response_model=schemas.ProdutoResposta
)
def obter_produto(
    produto_id: int,
    db: Session = Depends(obter_bd),
    utilizador=Depends(utilizador_actual)
):
    produto = db.get(models.Produto, produto_id)

    if produto is None:
        raise erro_http(404, "Produto não encontrado.")

    return produto


@app.patch(
    "/produtos/{produto_id}",
    response_model=schemas.ProdutoResposta
)
def actualizar_produto(
    produto_id: int,
    dados: schemas.ProdutoAtualizar,
    db: Session = Depends(obter_bd),
    utilizador=Depends(utilizador_actual)
):
    produto = db.get(models.Produto, produto_id)

    if produto is None:
        raise erro_http(404, "Produto não encontrado.")

    alteracoes = dados.model_dump(exclude_unset=True)

    if (
        "categoria_id" in alteracoes
        and alteracoes["categoria_id"] is not None
        and db.get(models.Categoria, alteracoes["categoria_id"]) is None
    ):
        raise erro_http(404, "Categoria não encontrada.")

    for campo, valor in alteracoes.items():
        setattr(produto, campo, valor)

    try:
        db.commit()
        db.refresh(produto)
    except IntegrityError:
        db.rollback()
        raise erro_http(409, "O código do produto já existe.")

    return produto


@app.delete("/produtos/{produto_id}", status_code=204)
def eliminar_produto(
    produto_id: int,
    db: Session = Depends(obter_bd),
    utilizador=Depends(exigir_admin)
):
    produto = db.get(models.Produto, produto_id)

    if produto is None:
        raise erro_http(404, "Produto não encontrado.")

    tem_vendas = db.query(models.ItemVenda).filter(
        models.ItemVenda.produto_id == produto_id
    ).first()

    if tem_vendas:
        raise erro_http(
            409,
            "Não é possível eliminar um produto que já consta em vendas."
        )

    db.delete(produto)
    db.commit()


# CLIENTES
@app.post(
    "/clientes",
    response_model=schemas.ClienteResposta,
    status_code=201
)
def criar_cliente(
    dados: schemas.ClienteCriar,
    db: Session = Depends(obter_bd),
    utilizador=Depends(utilizador_actual)
):
    cliente = models.Cliente(
        nome=dados.nome,
        telefone=dados.telefone,
        email=str(dados.email) if dados.email else None
    )
    db.add(cliente)
    db.commit()
    db.refresh(cliente)
    return cliente


@app.get(
    "/clientes",
    response_model=list[schemas.ClienteResposta]
)
def listar_clientes(
    db: Session = Depends(obter_bd),
    utilizador=Depends(utilizador_actual)
):
    return db.query(models.Cliente).order_by(
        models.Cliente.nome
    ).all()


@app.get(
    "/clientes/{cliente_id}",
    response_model=schemas.ClienteResposta
)
def obter_cliente(
    cliente_id: int,
    db: Session = Depends(obter_bd),
    utilizador=Depends(utilizador_actual)
):
    cliente = db.get(models.Cliente, cliente_id)

    if cliente is None:
        raise erro_http(404, "Cliente não encontrado.")

    return cliente


# FORNECEDORES
@app.post(
    "/fornecedores",
    response_model=schemas.FornecedorResposta,
    status_code=201
)
def criar_fornecedor(
    dados: schemas.FornecedorCriar,
    db: Session = Depends(obter_bd),
    utilizador=Depends(utilizador_actual)
):
    fornecedor = models.Fornecedor(
        nome=dados.nome,
        telefone=dados.telefone,
        email=str(dados.email) if dados.email else None
    )
    db.add(fornecedor)
    db.commit()
    db.refresh(fornecedor)
    return fornecedor


@app.get(
    "/fornecedores",
    response_model=list[schemas.FornecedorResposta]
)
def listar_fornecedores(
    db: Session = Depends(obter_bd),
    utilizador=Depends(utilizador_actual)
):
    return db.query(models.Fornecedor).order_by(
        models.Fornecedor.nome
    ).all()


# MOVIMENTOS DE STOCK
@app.post(
    "/stock/movimentos",
    response_model=schemas.MovimentoStockResposta,
    status_code=201
)
def criar_movimento(
    dados: schemas.MovimentoStockCriar,
    db: Session = Depends(obter_bd),
    utilizador=Depends(utilizador_actual)
):
    produto = db.get(models.Produto, dados.produto_id)

    if produto is None:
        raise erro_http(404, "Produto não encontrado.")

    if dados.tipo == "entrada":
        produto.quantidade += dados.quantidade

    elif dados.tipo == "saida":
        if produto.quantidade < dados.quantidade:
            raise erro_http(409, "Stock insuficiente.")
        produto.quantidade -= dados.quantidade

    elif dados.tipo == "ajuste":
        produto.quantidade = dados.quantidade

    movimento = models.MovimentoStock(
        produto_id=dados.produto_id,
        tipo=dados.tipo,
        quantidade=dados.quantidade,
        motivo=dados.motivo
    )

    db.add(movimento)
    db.commit()
    db.refresh(movimento)
    return movimento


@app.get(
    "/stock/movimentos",
    response_model=list[schemas.MovimentoStockResposta]
)
def listar_movimentos(
    produto_id: int | None = None,
    db: Session = Depends(obter_bd),
    utilizador=Depends(utilizador_actual)
):
    consulta = db.query(models.MovimentoStock)

    if produto_id is not None:
        consulta = consulta.filter(
            models.MovimentoStock.produto_id == produto_id
        )

    return consulta.order_by(
        models.MovimentoStock.id.desc()
    ).all()


# VENDAS
@app.post(
    "/vendas",
    response_model=schemas.VendaResposta,
    status_code=201
)
def criar_venda(
    dados: schemas.VendaCriar,
    db: Session = Depends(obter_bd),
    utilizador=Depends(utilizador_actual)
):
    if dados.cliente_id is not None:
        cliente = db.get(models.Cliente, dados.cliente_id)
        if cliente is None:
            raise erro_http(404, "Cliente não encontrado.")

    # Agrupar quantidades quando o mesmo produto aparece várias vezes.
    quantidades = {}
    for item in dados.itens:
        quantidades[item.produto_id] = (
            quantidades.get(item.produto_id, 0) + item.quantidade
        )

    produtos = {}
    for produto_id, quantidade in quantidades.items():
        produto = db.get(models.Produto, produto_id)

        if produto is None:
            raise erro_http(
                404, f"Produto {produto_id} não encontrado."
            )

        if produto.quantidade < quantidade:
            raise erro_http(
                409,
                f"Stock insuficiente para o produto {produto.nome}."
            )

        produtos[produto_id] = produto

    venda = models.Venda(
        cliente_id=dados.cliente_id,
        total=0,
        estado="concluida"
    )
    db.add(venda)
    db.flush()

    total = 0.0

    for produto_id, quantidade in quantidades.items():
        produto = produtos[produto_id]
        preco = float(produto.preco)
        subtotal = round(preco * quantidade, 2)

        item_venda = models.ItemVenda(
            venda_id=venda.id,
            produto_id=produto_id,
            quantidade=quantidade,
            preco_unitario=preco,
            subtotal=subtotal
        )
        db.add(item_venda)

        produto.quantidade -= quantidade
        total += subtotal

        db.add(
            models.MovimentoStock(
                produto_id=produto_id,
                tipo="saida",
                quantidade=quantidade,
                motivo=f"Venda #{venda.id}"
            )
        )

    venda.total = round(total, 2)

    try:
        db.commit()
    except Exception:
        db.rollback()
        raise erro_http(500, "Não foi possível concluir a venda.")

    venda_guardada = db.query(models.Venda).options(
        selectinload(models.Venda.itens)
    ).filter(
        models.Venda.id == venda.id
    ).first()

    return venda_guardada


@app.get(
    "/vendas",
    response_model=list[schemas.VendaResposta]
)
def listar_vendas(
    db: Session = Depends(obter_bd),
    utilizador=Depends(utilizador_actual)
):
    return db.query(models.Venda).options(
        selectinload(models.Venda.itens)
    ).order_by(models.Venda.id.desc()).all()


@app.get(
    "/vendas/{venda_id}",
    response_model=schemas.VendaResposta
)
def obter_venda(
    venda_id: int,
    db: Session = Depends(obter_bd),
    utilizador=Depends(utilizador_actual)
):
    venda = db.query(models.Venda).options(
        selectinload(models.Venda.itens)
    ).filter(
        models.Venda.id == venda_id
    ).first()

    if venda is None:
        raise erro_http(404, "Venda não encontrada.")

    return venda


# RELATÓRIOS
@app.get("/relatorios/resumo", response_model=schemas.ResumoRelatorio)
def resumo_relatorio(
    db: Session = Depends(obter_bd),
    utilizador=Depends(utilizador_actual)
):
    total_vendas = db.query(
        func.count(models.Venda.id)
    ).filter(
        models.Venda.estado == "concluida"
    ).scalar() or 0

    faturamento = db.query(
        func.coalesce(func.sum(models.Venda.total), 0)
    ).filter(
        models.Venda.estado == "concluida"
    ).scalar() or 0

    stock_baixo = db.query(
        func.count(models.Produto.id)
    ).filter(
        models.Produto.quantidade <= models.Produto.stock_minimo
    ).scalar() or 0

    return {
        "total_vendas": total_vendas,
        "faturamento": round(float(faturamento), 2),
        "produtos_em_stock_baixo": stock_baixo
    }
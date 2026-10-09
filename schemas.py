from datetime import datetime

from pydantic import BaseModel, Field, ConfigDict, EmailStr


class SchemaBase(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class CategoriaCriar(BaseModel):
    nome: str = Field(min_length=2, max_length=100)


class CategoriaResposta(SchemaBase):
    id: int
    nome: str


class ProdutoCriar(BaseModel):
    nome: str = Field(min_length=2, max_length=100)
    codigo: str = Field(min_length=1, max_length=50)
    preco: float = Field(gt=0)
    quantidade: int = Field(ge=0)
    stock_minimo: int = Field(default=5, ge=0)
    categoria_id: int | None = None


class ProdutoAtualizar(BaseModel):
    nome: str | None = Field(default=None, min_length=2, max_length=100)
    codigo: str | None = Field(default=None, min_length=1, max_length=50)
    preco: float | None = Field(default=None, gt=0)
    quantidade: int | None = Field(default=None, ge=0)
    stock_minimo: int | None = Field(default=None, ge=0)
    categoria_id: int | None = None


class ProdutoResposta(SchemaBase):
    id: int
    nome: str
    codigo: str
    preco: float
    quantidade: int
    stock_minimo: int
    categoria_id: int | None = None


class ClienteCriar(BaseModel):
    nome: str = Field(min_length=2, max_length=120)
    telefone: str | None = Field(default=None, max_length=30)
    email: EmailStr | None = None


class ClienteResposta(SchemaBase):
    id: int
    nome: str
    telefone: str | None
    email: str | None


class FornecedorCriar(BaseModel):
    nome: str = Field(min_length=2, max_length=120)
    telefone: str | None = Field(default=None, max_length=30)
    email: EmailStr | None = None


class FornecedorResposta(SchemaBase):
    id: int
    nome: str
    telefone: str | None
    email: str | None


class UtilizadorCriar(BaseModel):
    nome: str = Field(min_length=2, max_length=120)
    email: EmailStr
    senha: str = Field(min_length=8, max_length=128)


class UtilizadorLogin(BaseModel):
    email: EmailStr
    senha: str


class UtilizadorResposta(SchemaBase):
    id: int
    nome: str
    email: str
    papel: str


class TokenResposta(BaseModel):
    access_token: str
    token_type: str = "bearer"


class MovimentoStockCriar(BaseModel):
    produto_id: int = Field(gt=0)
    tipo: str = Field(pattern="^(entrada|saida|ajuste)$")
    quantidade: int = Field(gt=0)
    motivo: str | None = Field(default=None, max_length=500)


class MovimentoStockResposta(SchemaBase):
    id: int
    produto_id: int
    tipo: str
    quantidade: int
    motivo: str | None
    data: datetime


class ItemVendaCriar(BaseModel):
    produto_id: int = Field(gt=0)
    quantidade: int = Field(gt=0)


class VendaCriar(BaseModel):
    cliente_id: int | None = Field(default=None, gt=0)
    itens: list[ItemVendaCriar] = Field(min_length=1)


class ItemVendaResposta(SchemaBase):
    id: int
    produto_id: int
    quantidade: int
    preco_unitario: float
    subtotal: float


class VendaResposta(SchemaBase):
    id: int
    data: datetime
    total: float
    estado: str
    cliente_id: int | None
    itens: list[ItemVendaResposta]


class ResumoRelatorio(BaseModel):
    total_vendas: int
    faturamento: float
    produtos_em_stock_baixo: int
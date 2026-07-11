from pydantic import BaseModel, Field
from typing import Optional, Literal

class Params(BaseModel):
    target: Optional[str] = None        # sobre qué actúa (archivo, app, carpeta)
    destination: Optional[str] = None   # a dónde (para mover, copiar)
    content: Optional[str] = None       # contenido, si aplica

class Clasificacion(BaseModel):
    intent: Literal["file_op", "claude_code", "system", "conversacion", "desconocido"]
    action: str                          # verbo canónico: crear, mover, borrar, abrir...
    params: Params
    risk: Literal["bajo", "medio", "destructivo"]
    confidence: float = Field(ge=0.0, le=1.0)
    clarification_needed: Optional[str] = None
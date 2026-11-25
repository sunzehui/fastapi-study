from fastapi import APIRouter

router = APIRouter(
    prefix="/api",
    tags=["health"],
    responses={404: {"description": "Not found"}},
)


@router.get("/health")
def health():
    return {"Hello": "health"}
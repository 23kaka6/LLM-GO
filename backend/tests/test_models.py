from app.database import init_db
from app.model_service import create_model, get_model, list_models, soft_delete_model


async def test_model_key_is_masked_and_delete_is_soft(tmp_path):
    db = str(tmp_path / "t.db")
    await init_db(db)
    created = await create_model(db, name="DeepSeek", provider="deepseek",
                                 base_url="http://127.0.0.1:8001/v1", api_key="sk-test-12345678",
                                 model_id="deepseek-chat", temperature=0.2, max_tokens=4096,
                                 timeout_sec=120, extra_params={})
    listed = await list_models(db)
    assert listed[0]["api_key_masked"].startswith("sk-")
    assert "12345678" not in listed[0]["api_key_masked"]
    await soft_delete_model(db, created["id"])
    assert await list_models(db) == []
    assert await get_model(db, created["id"], include_deleted=True) is not None

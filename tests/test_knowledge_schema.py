import pytest
from pydantic import ValidationError

from app.schema.knowledge import MAX_BASE_NAME_LEN, CreateBaseRequest


def test_create_base_request_strips_name():
    assert CreateBaseRequest(name="  产品文档  ").name == "产品文档"


def test_create_base_request_allows_chinese_space_and_dot():
    assert CreateBaseRequest(name="知识 库.v1").name == "知识 库.v1"


@pytest.mark.parametrize(
    ("name", "message"),
    [
        ("   ", "不能为空"),
        ("x" * (MAX_BASE_NAME_LEN + 1), "不能超过"),
        ("a/b", "不能包含 /"),
        ("a\x00b", "控制字符"),
        ("a\x7fb", "控制字符"),
    ],
)
def test_create_base_request_rejects_bad_name(name, message):
    with pytest.raises(ValidationError, match=message):
        CreateBaseRequest(name=name)


def test_create_base_request_strips_then_checks_max_length():
    name = "x" * MAX_BASE_NAME_LEN
    assert CreateBaseRequest(name=name).name == name
    assert (
        CreateBaseRequest(name="  " + name + "  ").name == name
    )

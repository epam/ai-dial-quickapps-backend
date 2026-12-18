import pytest
from fastapi import FastAPI
from fastapi_injector import Injected, request_scope
from fastapi_injector.exceptions import RequestScopeError
from injector import Injector, Module, multiprovider
from starlette.testclient import TestClient

from quickapp.common.multibind_request_scope import multibind_request_scope
from tests.unit_tests.common import create_test_app


class _Item:
    pass


def _app_with(module: Module) -> FastAPI:
    app = create_test_app([module])

    @app.get("/")
    async def get_method(
        first: list[_Item] = Injected(list[_Item]),
        second: list[_Item] = Injected(list[_Item]),
    ):
        assert first[0] is second[0]
        return {}

    return app


def test_multiprovider_result_is_built_once_per_request():
    built: list[_Item] = []

    class _ItemsModule(Module):
        @multiprovider
        @multibind_request_scope
        def provide_items(self) -> list[_Item]:
            built.append(_Item())
            return [built[-1]]

    client = TestClient(_app_with(_ItemsModule()))

    assert client.get("/").status_code == 200
    assert len(built) == 1
    assert client.get("/").status_code == 200
    assert len(built) == 2


def test_each_contributor_is_cached_separately():
    built: list[str] = []

    class _First(_Item):
        pass

    class _Second(_Item):
        pass

    class _ItemsModule(Module):
        @multiprovider
        @multibind_request_scope
        def provide_first(self) -> list[_Item]:
            built.append("first")
            return [_First()]

        @multiprovider
        @multibind_request_scope
        def provide_second(self) -> list[_Item]:
            built.append("second")
            return [_Second()]

    app = _app_with(_ItemsModule())

    @app.get("/kinds")
    async def kinds(items: list[_Item] = Injected(list[_Item])) -> list[str]:
        return [type(item).__name__ for item in items]

    client = TestClient(app)

    assert client.get("/").status_code == 200
    assert sorted(built) == ["first", "second"]
    assert client.get("/kinds").json() == ["_First", "_Second"]


def test_plain_request_scope_on_a_multiprovider_fails():
    """Why ``multibind_request_scope`` exists; drop it once ``request_scope`` works here.

    Pins https://github.com/matyasrichter/fastapi-injector/issues/50: once that is fixed this test
    fails, and ``multibind_request_scope`` can be replaced with ``request_scope``.
    """

    class _ItemsModule(Module):
        @multiprovider
        @request_scope
        def provide_items(self) -> list[_Item]:
            return [_Item()]

    client = TestClient(_app_with(_ItemsModule()))

    with pytest.raises(KeyError):
        client.get("/")


def test_resolving_outside_a_request_fails():
    class _ItemsModule(Module):
        @multiprovider
        @multibind_request_scope
        def provide_items(self) -> list[_Item]:
            return [_Item()]

    app = create_test_app([_ItemsModule()])
    injector: Injector = app.state.injector

    with pytest.raises(RequestScopeError):
        injector.get(list[_Item])

"""File storage: the local folder and the R2 binding (with a fake bucket) behave the same."""

from types import SimpleNamespace

import pytest

from wiltech_labs_core import LocalFileStore, PrefixedFileStore, R2BindingFileStore, check_key, get_file_store

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


class FakeObject:
    def __init__(self, data: bytes, content_type: str):
        self._data = data
        self.httpMetadata = {"contentType": content_type}

    async def arrayBuffer(self):
        return self._data


class FakeBucket:
    """Just enough of an R2 binding: put, get, delete."""

    def __init__(self):
        self.objects: dict[str, FakeObject] = {}

    async def put(self, key, data, options):
        self.objects[key] = FakeObject(bytes(data), options["httpMetadata"]["contentType"])

    async def get(self, key):
        return self.objects.get(key)

    async def delete(self, key):
        self.objects.pop(key, None)


@pytest.fixture(params=["local", "r2"])
def store(request, tmp_path):
    return LocalFileStore(str(tmp_path)) if request.param == "local" else R2BindingFileStore(FakeBucket())


async def test_a_file_is_stored_read_back_and_removed(store):
    await store.put("documents/org-1/abc.pdf", b"%PDF-1.7", "application/pdf")
    found = await store.get("documents/org-1/abc.pdf")
    assert (found.data, found.content_type, found.size) == (b"%PDF-1.7", "application/pdf", 8)

    await store.put("documents/org-1/abc.pdf", b"v2", "text/plain")  # replaced
    assert (await store.get("documents/org-1/abc.pdf")).data == b"v2"

    await store.delete("documents/org-1/abc.pdf")
    await store.delete("documents/org-1/abc.pdf")  # twice is fine
    assert await store.get("documents/org-1/abc.pdf") is None


@pytest.mark.parametrize("key", ["../etc/passwd", "/abs", "a//b", ".hidden", "a/../b", "spaces here", ""])
def test_keys_can_t_escape_the_store(key):
    with pytest.raises(ValueError):
        check_key(key)


async def test_a_bad_key_is_refused_before_anything_is_written(tmp_path):
    with pytest.raises(ValueError):
        await LocalFileStore(str(tmp_path)).put("../outside", b"x")
    assert not (tmp_path.parent / "outside").exists()


def test_the_store_follows_the_runtime(tmp_path, monkeypatch):
    monkeypatch.delenv("FILE_STORE_MODE", raising=False)
    monkeypatch.setenv("FILES_DIR", str(tmp_path))
    assert isinstance(get_file_store(SimpleNamespace(scope={})), LocalFileStore)
    worker = SimpleNamespace(scope={"env": SimpleNamespace(FILES=FakeBucket())})
    assert isinstance(get_file_store(worker), R2BindingFileStore)
    monkeypatch.setenv("FILE_STORE_MODE", "r2_binding")
    with pytest.raises(RuntimeError):
        get_file_store(SimpleNamespace(scope={}))


async def test_a_prefixed_store_keeps_the_app_to_its_own_folder():
    bucket = FakeBucket()
    await bucket.put("other-app/media/a.png", b"theirs", {"httpMetadata": {"contentType": "image/png"}})
    store = PrefixedFileStore(R2BindingFileStore(bucket), "e-cards/")

    await store.put("media/a.png", b"ours", "image/png")
    assert set(bucket.objects) == {"other-app/media/a.png", "e-cards/media/a.png"}

    found = await store.get("media/a.png")
    assert (found.key, found.data, found.content_type) == ("media/a.png", b"ours", "image/png")

    await store.delete("media/a.png")
    assert set(bucket.objects) == {"other-app/media/a.png"}  # the other app's file is untouched
    assert await store.get("media/a.png") is None


@pytest.mark.parametrize("key", ["../other-app/media/a.png", "/other-app/media/a.png", ".."])
async def test_a_prefixed_store_can_t_reach_outside_its_folder(key):
    bucket = FakeBucket()
    store = PrefixedFileStore(R2BindingFileStore(bucket), "e-cards")
    with pytest.raises(ValueError):
        await store.put(key, b"x")
    assert bucket.objects == {}


@pytest.mark.parametrize("prefix", ["", "/", "../up", "a b"])
def test_a_folder_must_be_a_valid_key(prefix):
    with pytest.raises(ValueError):
        PrefixedFileStore(LocalFileStore("."), prefix)


def test_file_store_prefix_puts_the_runtime_s_store_in_a_folder(tmp_path, monkeypatch):
    monkeypatch.delenv("FILE_STORE_MODE", raising=False)
    monkeypatch.delenv("FILE_STORE_PREFIX", raising=False)
    worker = SimpleNamespace(scope={"env": SimpleNamespace(FILES=FakeBucket(), FILE_STORE_PREFIX="e-cards")})
    store = get_file_store(worker)
    assert isinstance(store, PrefixedFileStore) and store.prefix == "e-cards"

    monkeypatch.setenv("FILES_DIR", str(tmp_path))
    monkeypatch.setenv("FILE_STORE_PREFIX", "")  # unset or empty: keys as they are
    assert isinstance(get_file_store(SimpleNamespace(scope={})), LocalFileStore)

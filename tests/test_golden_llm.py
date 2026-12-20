import pytest

from akb import golden_llm
from akb.golden_gen import GenerationError
from akb.tutor.llm_cascade import AllProvidersFailed


class Result:
    def __init__(self, content, provider):
        self.content, self.provider = content, provider


class Cascade:
    def __init__(self, provider="groq", fail=False):
        self.provider, self.fail, self.calls = provider, fail, []

    def generate(self, system, user, local_only=False):
        self.calls.append(local_only)
        if self.fail:
            error = AllProvidersFailed(["groq: HTTP 429", "ollama: нет связи"])
            error.errors = ["groq: HTTP 429", "ollama: нет связи"]
            raise error
        return Result("{}", self.provider)


def test_cloud_and_local_flags():
    cascade = Cascade("groq")
    reply = golden_llm.make(cascade)("p", True)
    assert reply.cloud is True and reply.provider == "groq" and cascade.calls == [False]
    local = Cascade("ollama")
    reply = golden_llm.make(local)("p", False)
    assert reply.cloud is False and local.calls == [True]


def test_all_failed_becomes_502():
    with pytest.raises(GenerationError) as error:
        golden_llm.make(Cascade(fail=True))("p", True)
    assert error.value.status == 502 and "429" in str(error.value)

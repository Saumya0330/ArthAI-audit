"""Dramatiq broker configuration. Import this module before defining/using any actor."""
import dramatiq
from dramatiq.brokers.redis import RedisBroker
from dramatiq.brokers.stub import StubBroker

from app.config import settings


def build_broker() -> dramatiq.Broker:
    if settings.use_stub_broker:
        return StubBroker()
    return RedisBroker(url=settings.redis_url)


broker = build_broker()
dramatiq.set_broker(broker)

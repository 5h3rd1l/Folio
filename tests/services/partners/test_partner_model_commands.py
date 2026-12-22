"""Partner /model browse and selection use only visible catalog options."""

from __future__ import annotations

from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import MagicMock

from deeptutor.partners.bus.events import InboundMessage
from deeptutor.services.partners import commands as commands_mod
from deeptutor.services.partners.commands import PartnerCommandHandler
from deeptutor.services.partners.manager import PartnerConfig


def _catalog() -> dict:
    return {
        "services": {
            "llm": {
                "active_profile_id": "alpha",
                "active_model_id": "alpha-one",
                "profiles": [
                    {
                        "id": "alpha",
                        "name": "Alpha account",
                        "binding": "openai",
                        "models": [
                            {"id": "alpha-one", "name": "Shared", "model": "alpha/one"},
                            {"id": "alpha-two", "name": "Shared", "model": "alpha/two"},
                        ],
                    },
                    {
                        "id": "beta",
                        "name": "Beta account",
                        "binding": "openai",
                        "models": [
                            {"id": "beta-one", "name": "Distinct", "model": "beta/one"},
                        ],
                    },
                ],
            }
        }
    }


def _message(content: str, *, actor=None, chat_type: str = "p2p") -> InboundMessage:
    return InboundMessage(
        channel="feishu",
        sender_id="owner",
        chat_id="owner" if chat_type == "p2p" else "group",
        content=content,
        metadata={"chat_type": chat_type},
        actor=actor,
    )


def _handler(monkeypatch, *, config: PartnerConfig | None = None, save=None):
    service = SimpleNamespace(load=MagicMock(return_value=_catalog()), refresh_models=MagicMock())
    monkeypatch.setattr(commands_mod, "get_model_catalog_service", lambda: service)
    monkeypatch.setattr(commands_mod, "can_manage_partner", lambda _partner_id, _actor: True)
    handler = PartnerCommandHandler(
        partner_id="ada",
        config=config or PartnerConfig(name="Ada"),
        store=MagicMock(),
        save_config=save,
    )
    return handler, service








def test_picker_can_select_model_id_when_profile_has_duplicate_wire_names(monkeypatch) -> None:
    config = PartnerConfig(name="Ada")
    handler, service = _handler(monkeypatch, config=config)
    catalog = service.load.return_value
    catalog["services"]["llm"]["profiles"][0]["models"][1]["model"] = "alpha/one"
    actor = SimpleNamespace(is_admin=True)

    typed = handler.dispatch(_message("/model alpha alpha/one", actor=actor))
    assert typed is not None and "ambiguous" in typed.content

    picker_message = _message("/model alpha alpha-two", actor=actor)
    picker_message.metadata["_feishu_model_picker_id"] = "server-owned-picker"
    selected = handler.dispatch(picker_message)

    assert selected is not None and selected.metadata == {"_feishu_model_switch_success": True}
    assert config.llm_selection == {"profile_id": "alpha", "model_id": "alpha-two"}

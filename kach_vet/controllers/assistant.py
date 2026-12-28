"""KachCare Assistant. Every chat is looked up by its owner first; then sudo() does the work.

A question is saved in one call and answered in a second one, so an emergency is on screen at once
and a question is never lost when the AI service is slow or down.
"""
from odoo import http
from odoo.http import request

from ..models.kach_vet_ai import QUESTION_LENGTH, KachVetAiError
from .base import ApiError, api_route, invalid, not_found, page, paging
from .consultations import _allowed


def assistant_open():
    # sudo: only answers yes or no; the key itself never leaves the server
    return request.env["kach_vet.ai.chat"].sudo()._kach_vet_open_to(request.env.user)


def _partner():
    return request.env.user.partner_id


def _chats():
    if not assistant_open():
        raise not_found()
    return request.env["kach_vet.ai.chat"].sudo()


def _chat(chat_id):
    chat = _chats().search([("id", "=", chat_id), ("partner_id", "=", _partner().id)])
    if not chat:
        raise not_found()
    return chat


def _question(body):
    text = str(body.get("text") or "").strip()
    if len(text) < 2:
        raise invalid({"text": "Write your question."})
    if len(text) > QUESTION_LENGTH:
        raise invalid({"text": "Use no more than %s characters." % QUESTION_LENGTH})
    if not _chats()._kach_vet_left_today(_partner()):
        raise ApiError(429, "daily_limit", "You've asked all your questions for today. Ask a vet, or come back tomorrow.")
    return text


def ser_message(message):
    return {"id": message.id, "author": message.author, "body": message.body, "date": message.create_date,
            "emergency": message.emergency, "outcome": message.outcome or None, "sources": message.sources or [],
            "feedback": message.feedback or None}


def ser_card(chat):
    return {"id": chat.id, "title": chat.name, "date": chat.last_on}


def ser_chat(chat):
    return dict(ser_card(chat), emergency=chat.emergency, messages=[ser_message(m) for m in chat.message_ids],
                waiting=chat.message_ids[-1:].author == "customer",
                about=chat.product_id.kach_vet_version_id.name or chat.article_id.version_id.name or None,
                left=chat._kach_vet_left_today(_partner()))


def _published(model, record_id):
    records = request.env[model].sudo()
    if not isinstance(record_id, int):
        return records
    return records.search(records._kach_vet_published_domain() + [("id", "=", record_id)])


class KachVetAssistantApi(http.Controller):

    @api_route("/assistant/chats", methods=("GET", "POST"), idempotent=True)
    def chats(self, body, **params):
        if request.httprequest.method == "GET":
            limit, offset = paging(params)
            found = _chats().search([("partner_id", "=", _partner().id)], limit=limit + 1, offset=offset)
            return dict(page(found, limit, offset, ser_card), left=_chats()._kach_vet_left_today(_partner()))
        text = _question(body)
        chat = _chats().create({
            "name": text[:120], "partner_id": _partner().id, "product_id": _published("product.template", body.get("product_id")).id,
            "article_id": _published("kach_vet.article", body.get("article_id")).id})
        chat._kach_vet_ask(text)
        return ser_chat(chat), 201

    @api_route("/assistant/chats/<int:chat_id>")
    def chat(self, body, chat_id, **params):
        return ser_chat(_chat(chat_id))

    @api_route("/assistant/chats/<int:chat_id>/messages", methods=("POST",), idempotent=True)
    def ask(self, body, chat_id, **params):
        chat = _chat(chat_id)
        if chat.message_ids[-1:].author == "customer":
            raise ApiError(409, "conflict", "Wait for the answer to your last question.")
        chat._kach_vet_ask(_question(body))
        return ser_chat(chat), 201

    @api_route("/assistant/chats/<int:chat_id>/answer", methods=("POST",), rate=(20, 60))
    def answer(self, body, chat_id, **params):
        chat = _chat(chat_id)
        try:
            chat._kach_vet_answer()
        except KachVetAiError as error:
            raise ApiError(503, "assistant_unavailable", str(error))
        return ser_chat(chat)

    @api_route("/assistant/messages/<int:message_id>/feedback", methods=("POST",))
    def feedback(self, body, message_id, **params):
        message = _chats().search([("partner_id", "=", _partner().id), ("message_ids", "in", [message_id])]).message_ids.filtered(
            lambda m: m.id == message_id and m.author == "assistant")
        if not message:
            raise not_found()
        if not isinstance(body.get("helpful"), bool):
            raise invalid({"helpful": "Choose thumbs up or down."})
        message.feedback = "up" if body["helpful"] else "down"
        return ser_message(message)

    @api_route("/assistant/chats/<int:chat_id>/case", methods=("POST",), rate=(10, 3600))
    def to_vet(self, body, chat_id, **params):
        _allowed()
        return {"case_id": _chat(chat_id)._kach_vet_to_case().id}, 201

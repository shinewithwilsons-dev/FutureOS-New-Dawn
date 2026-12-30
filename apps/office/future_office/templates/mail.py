# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Future Mail templates: ready messages and signatures. The first line of a message file is its subject."""
from __future__ import annotations

from pathlib import Path

from ..i18n import tr as _
from . import template


def message(id: str, title: str, words: str, subject: str, lines: list[str], group: str = "Messages"):
    def make(path):
        Path(path).write_text(_(subject) + "\n\n" + "\n\n".join(_(x) for x in lines) + "\n", encoding="utf-8")
    template("mail", id, title, group, words)(make)


def signature(id: str, title: str, words: str, lines: list[str]):
    def make(path):
        Path(path).write_text("\n" + "\n".join(_(x) for x in lines) + "\n", encoding="utf-8")
    template("mail", id, title, "Signatures", words)(make)


NAME, HELLO = "[your name]", "Hello [name],"
message("thanks", "Thank you", "thanks grateful", "Thank you", [HELLO, "Thank you for [what they did]. It made a real difference.", "Best wishes,", NAME])
message("got-it", "Got it, answer to follow", "received acknowledge reply later", "I've got your message", [HELLO, "Thank you for your message. I have read it and will send you a full answer by [day].", "If it can't wait, please ring me on [number].", "Kind regards,", NAME])
message("meeting", "Ask for a meeting", "invite appointment call", "Can we meet about [subject]?", [HELLO, "I would like to talk with you about [subject]. It should take about [30] minutes.", "I am free on:\n- [day and time]\n- [day and time]", "If neither suits you, tell me what does.", "Kind regards,", NAME])
message("after-meeting", "After a meeting", "follow up actions summary", "What we agreed about [subject]", [HELLO, "Thank you for your time today. This is what I noted down:", "- [who] will [what] by [when]\n- [who] will [what] by [when]", "Please tell me if I have missed anything.", "Kind regards,", NAME])
message("invoice", "Send an invoice", "bill payment money", "Invoice [number]", [HELLO, "Here is invoice [number] for [what it was for], [amount] in all. Please pay by [date].", "The bank details are on the invoice. Any questions, just reply to this message.", "Thank you for your business.", NAME])
message("late-payment", "Payment reminder", "overdue late invoice polite", "Reminder: invoice [number]", [HELLO, "Invoice [number] for [amount] was due on [date], and I can't see the payment yet.", "If you have already paid, please ignore this. If something is wrong with the invoice, tell me and I will put it right.", "Kind regards,", NAME])
message("complaint", "Make a complaint", "refund problem faulty", "Complaint about [order or booking number]", ["Hello,", "On [date] I bought [what] from you. The order number is [number].", "The problem is: [what went wrong].", "I would like you to [refund, repair or replace it] by [date]. I have kept the receipt and photos.", "Yours faithfully,", NAME + "\n[your address and phone]"])
message("apology", "Say sorry", "apologise mistake delay", "Sorry about [what happened]", [HELLO, "I am sorry about [what happened]. It should not have happened.", "To put it right I will [what you will do], and you will have it by [date].", "Sincerely,", NAME])
message("no-thanks", "Politely say no", "decline refuse", "About [subject]", [HELLO, "Thank you for thinking of me. I can't say yes this time, because [reason].", "I hope it goes well.", "Best wishes,", NAME])
message("away", "I'm away", "out of office holiday", "Away until [date]", ["Hello,", "I am away until [date] and won't be reading my messages.", "If you need someone before then, please write to [name] at [email address].", NAME])
message("job", "Apply for a job", "cv application vacancy", "Application for [job title]", ["Dear [name],", "I would like to apply for the job of [job title] that I saw [where].", "I have [number] years' experience of [what], and in my last job I [what you are proud of].", "My CV and a letter are attached. I can start on [date].", "Yours sincerely,", NAME + "\n[phone]"])
message("invite", "Invite people", "party event rsvp", "You're invited: [event]", [HELLO, "Please come to [event].", "When: [day and time]\nWhere: [place]\nBring: [anything they need]", "Let me know by [date] if you can make it, and about any food needs.", NAME])
signature("sig-simple", "Signature: simple", "name phone", [NAME, "[phone]"])
signature("sig-work", "Signature: work", "company job title", [NAME, "[job title], [company]", "[phone]  |  [website]", "[address]"])
signature("sig-club", "Signature: club or charity", "volunteer society", [NAME, "[what you do] for [club or charity]", "[website]  |  Registered charity [number]"])
signature("sig-student", "Signature: student", "college university", [NAME, "[course], [college or university]", "[email address]"])

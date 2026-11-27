from django.conf import settings
from django.db import DatabaseError, transaction
from django.db.models import Count, Q
from django.http import HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods, require_POST

from .demo import DEMO_TEXT, DEMO_TITLE
from .forms import CardEditForm, SourceForm
from .models import Flashcard, Source
from .services import GenerationError, generate_cards


def home(request):
    mode = str(getattr(settings, "TEACHME_MODE", "demo") or "demo").strip().lower()

    if request.method == "POST":
        form = SourceForm(request.POST)

        if form.is_valid():
            try:
                cards = generate_cards(form.cleaned_data["text"])
            except GenerationError as exc:
                form.add_error(None, str(exc))
            else:
                try:
                    with transaction.atomic():
                        source = Source.objects.create(
                            title=form.cleaned_data["title"],
                            text=form.cleaned_data["text"],
                            generation_mode=mode,
                        )
                        Flashcard.objects.bulk_create(
                            [
                                Flashcard(
                                    source=source,
                                    position=position,
                                    question=card["question"],
                                    answer=card["answer"],
                                    source_quote=card["source_quote"],
                                )
                                for position, card in enumerate(cards, start=1)
                            ]
                        )
                except DatabaseError:
                    form.add_error(
                        None,
                        "Не удалось сохранить конспект и карточки. Попробуйте ещё раз.",
                    )
                else:
                    return redirect("source_detail", pk=source.pk)
    else:
        form = SourceForm(
            initial={
                "title": DEMO_TITLE,
                "text": DEMO_TEXT,
            }
        )

    sources = Source.objects.order_by("-created_at", "-id")
    return render(
        request,
        "study/home.html",
        {
            "form": form,
            "mode": mode,
            "sources": sources,
        },
    )


def source_detail(request, pk):
    source = get_object_or_404(Source, pk=pk)

    all_cards = source.cards.order_by("position", "pk")
    counts = all_cards.aggregate(
        total_count=Count("pk"),
        verified_count=Count("pk", filter=Q(is_verified=True)),
    )
    total_count = counts["total_count"]
    verified_count = counts["verified_count"]
    pending_count = total_count - verified_count

    current_status = request.GET.get("status", "all")
    if current_status not in {"all", "pending", "verified"}:
        current_status = "all"

    if current_status == "pending":
        cards = all_cards.filter(is_verified=False)
    elif current_status == "verified":
        cards = all_cards.filter(is_verified=True)
    else:
        cards = all_cards

    return render(
        request,
        "study/source_detail.html",
        {
            "source": source,
            "cards": cards,
            "total_count": total_count,
            "verified_count": verified_count,
            "pending_count": pending_count,
            "current_status": current_status,
        },
    )


def card_edit(request, source_pk, card_pk):
    source = get_object_or_404(Source, pk=source_pk)
    card = get_object_or_404(Flashcard, pk=card_pk, source=source)

    if request.method == "POST":
        form = CardEditForm(request.POST, source_text=source.text)

        if form.is_valid():
            card.question = form.cleaned_data["question"]
            card.answer = form.cleaned_data["answer"]
            card.source_quote = form.cleaned_data["source_quote"]
            card.is_verified = False
            card.save(
                update_fields=[
                    "question",
                    "answer",
                    "source_quote",
                    "is_verified",
                ]
            )
            return redirect("source_detail", pk=source.pk)
    else:
        form = CardEditForm(
            source_text=source.text,
            initial={
                "question": card.question,
                "answer": card.answer,
                "source_quote": card.source_quote,
            },
        )

    return render(
        request,
        "study/card_form.html",
        {
            "source": source,
            "card": card,
            "form": form,
        },
    )


@require_http_methods(["GET", "POST"])
def card_delete(request, pk):
    card = get_object_or_404(Flashcard, pk=pk)
    source_id = card.source_id

    if request.method == "POST":
        card.delete()
        return redirect("source_detail", pk=source_id)

    return render(
        request,
        "study/card_confirm_delete.html",
        {
            "source": card.source,
            "card": card,
        },
    )


@require_POST
def card_review(request, pk):
    card = get_object_or_404(Flashcard, pk=pk)
    actions = request.POST.getlist("action")

    if len(actions) != 1 or actions[0] not in {"verify", "reset"}:
        return HttpResponseBadRequest("Неизвестное действие.")

    card.is_verified = actions[0] == "verify"
    card.save(update_fields=["is_verified"])

    return redirect("source_detail", pk=card.source_id)
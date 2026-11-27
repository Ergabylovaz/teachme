from copy import deepcopy
from unittest.mock import patch

from django.db import DatabaseError
from django.test import TestCase, override_settings
from django.urls import reverse

from .demo import DEMO_CARDS, DEMO_TEXT
from .models import Flashcard, Source
from .services import GenerationError, validate_cards


class StudyViewTests(TestCase):
    @override_settings(TEACHME_MODE="demo")
    def test_valid_demo_post_saves_source_and_cards_then_redirects(self):
        response = self.client.post(
            reverse("home"),
            {
                "title": "Компьютерные сети",
                "text": DEMO_TEXT,
            },
        )

        source = Source.objects.get()
        self.assertRedirects(
            response,
            reverse("source_detail", kwargs={"pk": source.pk}),
        )
        self.assertEqual(Source.objects.count(), 1)
        self.assertEqual(Flashcard.objects.count(), 3)
        self.assertEqual(source.generation_mode, "demo")
        self.assertEqual(
            list(source.cards.order_by("position").values_list("position", flat=True)),
            [1, 2, 3],
        )

    @override_settings(TEACHME_MODE="live")
    def test_short_text_does_not_call_provider(self):
        with patch("study.views.generate_cards") as generate_cards:
            response = self.client.post(
                reverse("home"),
                {
                    "title": "Короткий текст",
                    "text": "Слишком коротко",
                },
            )

        generate_cards.assert_not_called()
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].is_bound)
        self.assertIn("text", response.context["form"].errors)
        self.assertEqual(Source.objects.count(), 0)
        self.assertEqual(Flashcard.objects.count(), 0)

    def test_invalid_quote_rejects_the_entire_card_result(self):
        cards = deepcopy(DEMO_CARDS)
        cards[1]["source_quote"] = "Такой цитаты нет в конспекте."

        with self.assertRaises(GenerationError):
            validate_cards({"cards": cards}, DEMO_TEXT)

    @override_settings(TEACHME_MODE="live")
    def test_provider_error_returns_bound_form_without_database_writes(self):
        submitted_text = "Это достаточно длинный текст для проверки формы. " * 3

        with patch(
            "study.views.generate_cards",
            side_effect=GenerationError("Не удалось создать карточки."),
        ):
            response = self.client.post(
                reverse("home"),
                {
                    "title": "Тестовый конспект",
                    "text": submitted_text,
                },
            )

        form = response.context["form"]
        self.assertEqual(response.status_code, 200)
        self.assertTrue(form.is_bound)
        self.assertEqual(form.data["text"], submitted_text)
        self.assertIn("Не удалось создать карточки.", form.non_field_errors())
        self.assertEqual(Source.objects.count(), 0)
        self.assertEqual(Flashcard.objects.count(), 0)

    @override_settings(TEACHME_MODE="demo")
    def test_database_error_after_first_card_rolls_back_source_and_card(self):
        real_bulk_create = Flashcard.objects.bulk_create

        def insert_first_card_then_fail(cards, **kwargs):
            real_bulk_create(cards[:1], **kwargs)
            raise DatabaseError("Simulated failure while saving the second card.")

        with patch.object(
            Flashcard.objects,
            "bulk_create",
            side_effect=insert_first_card_then_fail,
        ):
            response = self.client.post(
                reverse("home"),
                {
                    "title": "Компьютерные сети",
                    "text": DEMO_TEXT,
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].is_bound)
        self.assertEqual(Source.objects.count(), 0)
        self.assertEqual(Flashcard.objects.count(), 0)

    @override_settings(TEACHME_MODE="live")
    def test_repeated_detail_gets_do_not_call_provider_or_change_database(self):
        source = Source.objects.create(
            title="Сохранённый конспект",
            text=DEMO_TEXT,
            generation_mode="demo",
        )
        Flashcard.objects.create(
            source=source,
            position=1,
            question="Вопрос",
            answer="Ответ",
            source_quote=DEMO_CARDS[0]["source_quote"],
        )
        source_count_before = Source.objects.count()
        card_count_before = Flashcard.objects.count()
        detail_url = reverse("source_detail", kwargs={"pk": source.pk})

        with patch("study.views.generate_cards") as generate_cards:
            first_response = self.client.get(detail_url)
            second_response = self.client.get(detail_url)

        generate_cards.assert_not_called()
        self.assertEqual(first_response.status_code, 200)
        self.assertEqual(second_response.status_code, 200)
        self.assertEqual(Source.objects.count(), source_count_before)
        self.assertEqual(Flashcard.objects.count(), card_count_before)
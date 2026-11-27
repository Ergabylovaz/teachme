from unittest.mock import patch

from django.db import DatabaseError
from django.test import Client, TestCase, override_settings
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
        cards = [dict(card) for card in DEMO_CARDS]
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
            raise DatabaseError("Simulated failure while saving the next card.")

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


class StudyEditorTests(TestCase):
    def setUp(self):
        self.source = Source.objects.create(
            title="Компьютерные сети",
            text=DEMO_TEXT,
            generation_mode="demo",
        )
        self.cards = []

        for position, demo_card in enumerate(DEMO_CARDS, start=1):
            self.cards.append(
                Flashcard.objects.create(
                    source=self.source,
                    position=position,
                    question=demo_card["question"],
                    answer=demo_card["answer"],
                    source_quote=demo_card["source_quote"],
                    is_verified=(position == 2),
                )
            )

        self.generate_cards_patch = patch("study.views.generate_cards")
        self.generate_cards_mock = self.generate_cards_patch.start()
        self.addCleanup(self.generate_cards_patch.stop)

    def detail_url(self, source=None):
        source = source or self.source
        return reverse("source_detail", kwargs={"pk": source.pk})

    def edit_url(self, card=None, source=None):
        card = card or self.cards[0]
        source = source or card.source
        return reverse(
            "card_edit",
            kwargs={
                "source_pk": source.pk,
                "card_pk": card.pk,
            },
        )

    def delete_url(self, card=None):
        card = card or self.cards[0]
        return reverse("card_delete", kwargs={"pk": card.pk})

    def review_url(self, card=None):
        card = card or self.cards[0]
        return reverse("card_review", kwargs={"pk": card.pk})

    def valid_edit_data(self, card=None, **overrides):
        card = card or self.cards[0]
        data = {
            "question": card.question,
            "answer": card.answer,
            "source_quote": card.source_quote,
        }
        data.update(overrides)
        return data

    def test_edit_get_shows_current_values_without_writing(self):
        original_values = (
            self.cards[0].question,
            self.cards[0].answer,
            self.cards[0].source_quote,
            self.cards[0].is_verified,
        )

        response = self.client.get(self.edit_url())

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["form"]["question"].value(), original_values[0])
        self.assertEqual(response.context["form"]["answer"].value(), original_values[1])
        self.assertEqual(
            response.context["form"]["source_quote"].value(),
            original_values[2],
        )

        self.cards[0].refresh_from_db()
        self.assertEqual(
            (
                self.cards[0].question,
                self.cards[0].answer,
                self.cards[0].source_quote,
                self.cards[0].is_verified,
            ),
            original_values,
        )
        self.generate_cards_mock.assert_not_called()

    def test_valid_edit_updates_only_card_and_resets_review_status(self):
        card = self.cards[1]
        old_source_id = card.source_id
        old_position = card.position
        new_question = "Для чего используется DNS?"
        new_answer = "DNS помогает найти IP-адрес по доменному имени."

        response = self.client.post(
            self.edit_url(card),
            self.valid_edit_data(
                card,
                question=new_question,
                answer=new_answer,
            ),
        )

        self.assertRedirects(response, self.detail_url())
        card.refresh_from_db()
        self.assertEqual(card.question, new_question)
        self.assertEqual(card.answer, new_answer)
        self.assertEqual(card.source_id, old_source_id)
        self.assertEqual(card.position, old_position)
        self.assertFalse(card.is_verified)
        self.assertEqual(self.source.cards.count(), 3)
        self.generate_cards_mock.assert_not_called()

    def test_invalid_edit_values_are_shown_without_database_writes(self):
        card = self.cards[0]
        original_values = (card.question, card.answer, card.source_quote)
        cases = [
            (
                "empty_fields",
                {
                    "question": "",
                    "answer": "",
                    "source_quote": "",
                },
                {"question", "answer", "source_quote"},
            ),
            (
                "question_too_long",
                self.valid_edit_data(card, question="q" * 301),
                {"question"},
            ),
            (
                "quote_not_in_source",
                self.valid_edit_data(
                    card,
                    source_quote="Этой цитаты нет в исходном тексте.",
                ),
                {"source_quote"},
            ),
        ]

        for case_name, data, expected_errors in cases:
            with self.subTest(case=case_name):
                response = self.client.post(self.edit_url(card), data)

                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context["form"].is_bound)
                self.assertTrue(
                    expected_errors.issubset(
                        set(response.context["form"].errors.keys())
                    )
                )
                self.assertEqual(
                    response.context["form"]["question"].value(),
                    data.get("question"),
                )
                self.assertEqual(
                    response.context["form"]["answer"].value(),
                    data.get("answer"),
                )
                self.assertEqual(
                    response.context["form"]["source_quote"].value(),
                    data.get("source_quote"),
                )

                card.refresh_from_db()
                self.assertEqual(
                    (card.question, card.answer, card.source_quote),
                    original_values,
                )
                self.assertEqual(self.source.cards.count(), 3)

        self.generate_cards_mock.assert_not_called()

    def test_posted_source_position_and_status_are_not_editable_fields(self):
        card = self.cards[0]
        other_source = Source.objects.create(
            title="Другой конспект",
            text=DEMO_TEXT,
            generation_mode="demo",
        )

        data = self.valid_edit_data(
            card,
            question="Исправленный вопрос",
            source=other_source.pk,
            source_id=other_source.pk,
            position=99,
            is_verified="on",
        )
        response = self.client.post(self.edit_url(card), data)

        self.assertRedirects(response, self.detail_url())
        card.refresh_from_db()
        self.assertEqual(card.question, "Исправленный вопрос")
        self.assertEqual(card.source_id, self.source.pk)
        self.assertEqual(card.position, 1)
        self.assertFalse(card.is_verified)
        self.generate_cards_mock.assert_not_called()

    def test_delete_get_and_cancel_do_not_delete_card(self):
        card = self.cards[0]

        response = self.client.get(self.delete_url(card))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(Flashcard.objects.count(), 3)
        self.assertTrue(Flashcard.objects.filter(pk=card.pk).exists())

        cancel_response = self.client.get(self.detail_url())
        self.assertEqual(cancel_response.status_code, 200)
        self.assertEqual(Flashcard.objects.count(), 3)
        self.assertTrue(Flashcard.objects.filter(pk=card.pk).exists())
        self.assertTrue(Source.objects.filter(pk=self.source.pk).exists())
        self.generate_cards_mock.assert_not_called()

    def test_delete_post_removes_only_selected_card(self):
        card = self.cards[1]
        sibling_ids = {self.cards[0].pk, self.cards[2].pk}
        source_id = card.source_id

        response = self.client.post(self.delete_url(card))

        self.assertRedirects(
            response,
            reverse("source_detail", kwargs={"pk": source_id}),
        )
        self.assertFalse(Flashcard.objects.filter(pk=card.pk).exists())
        self.assertTrue(Source.objects.filter(pk=source_id).exists())
        self.assertEqual(
            set(
                Source.objects.get(pk=source_id)
                .cards.values_list("pk", flat=True)
            ),
            sibling_ids,
        )
        self.assertEqual(
            list(
                Source.objects.get(pk=source_id)
                .cards.order_by("position", "pk")
                .values_list("position", flat=True)
            ),
            [1, 3],
        )
        self.generate_cards_mock.assert_not_called()

    def test_review_is_post_only_idempotent_and_resets_explicitly(self):
        card = self.cards[0]

        get_response = self.client.get(self.review_url(card))
        self.assertEqual(get_response.status_code, 405)
        card.refresh_from_db()
        self.assertFalse(card.is_verified)

        invalid_action_response = self.client.post(
            self.review_url(card),
            {"action": "toggle"},
        )
        self.assertEqual(invalid_action_response.status_code, 400)
        card.refresh_from_db()
        self.assertFalse(card.is_verified)

        first_verify = self.client.post(
            self.review_url(card),
            {"action": "verify"},
        )
        self.assertRedirects(first_verify, self.detail_url())
        card.refresh_from_db()
        self.assertTrue(card.is_verified)

        second_verify = self.client.post(
            self.review_url(card),
            {"action": "verify"},
        )
        self.assertRedirects(second_verify, self.detail_url())
        card.refresh_from_db()
        self.assertTrue(card.is_verified)

        reset = self.client.post(
            self.review_url(card),
            {"action": "reset"},
        )
        self.assertRedirects(reset, self.detail_url())
        card.refresh_from_db()
        self.assertFalse(card.is_verified)
        self.generate_cards_mock.assert_not_called()

    def test_mutating_posts_without_csrf_token_are_rejected(self):
        csrf_client = Client(enforce_csrf_checks=True)
        card = self.cards[0]

        edit_response = csrf_client.post(
            self.edit_url(card),
            self.valid_edit_data(card, answer="Изменённый ответ"),
        )
        delete_response = csrf_client.post(self.delete_url(card))
        review_response = csrf_client.post(
            self.review_url(card),
            {"action": "verify"},
        )

        self.assertEqual(edit_response.status_code, 403)
        self.assertEqual(delete_response.status_code, 403)
        self.assertEqual(review_response.status_code, 403)

        card.refresh_from_db()
        self.assertEqual(card.answer, DEMO_CARDS[0]["answer"])
        self.assertFalse(card.is_verified)
        self.assertEqual(self.source.cards.count(), 3)
        self.generate_cards_mock.assert_not_called()

    def test_filters_are_scoped_to_source_and_keep_whole_source_counts(self):
        other_source = Source.objects.create(
            title="Другой конспект",
            text=DEMO_TEXT,
            generation_mode="demo",
        )
        Flashcard.objects.create(
            source=other_source,
            position=1,
            question="Чужой проверенный вопрос",
            answer="Чужой ответ",
            source_quote=DEMO_CARDS[0]["source_quote"],
            is_verified=True,
        )
        Flashcard.objects.create(
            source=other_source,
            position=2,
            question="Чужой непроверенный вопрос",
            answer="Чужой ответ",
            source_quote=DEMO_CARDS[1]["source_quote"],
            is_verified=False,
        )

        pending_response = self.client.get(
            self.detail_url(),
            {"status": "pending"},
        )
        pending_cards = list(pending_response.context["cards"])
        self.assertEqual(
            {card.pk for card in pending_cards},
            {self.cards[0].pk, self.cards[2].pk},
        )
        self.assertTrue(all(card.source_id == self.source.pk for card in pending_cards))
        self.assertEqual(pending_response.context["total_count"], 3)
        self.assertEqual(pending_response.context["verified_count"], 1)
        self.assertEqual(pending_response.context["pending_count"], 2)

        verified_response = self.client.get(
            self.detail_url(),
            {"status": "verified"},
        )
        verified_cards = list(verified_response.context["cards"])
        self.assertEqual([card.pk for card in verified_cards], [self.cards[1].pk])
        self.assertEqual(verified_response.context["total_count"], 3)
        self.assertEqual(verified_response.context["verified_count"], 1)
        self.assertEqual(verified_response.context["pending_count"], 2)

        unknown_filter_response = self.client.get(
            self.detail_url(),
            {"status": "unknown"},
        )
        unknown_filter_cards = list(unknown_filter_response.context["cards"])
        self.assertEqual(
            {card.pk for card in unknown_filter_cards},
            {card.pk for card in self.cards},
        )
        self.assertEqual(
            unknown_filter_response.context["current_status"],
            "all",
        )
        self.generate_cards_mock.assert_not_called()

    def test_empty_filter_shows_message_and_link_to_all_cards(self):
        self.source.cards.update(is_verified=True)

        response = self.client.get(
            self.detail_url(),
            {"status": "pending"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(list(response.context["cards"]), [])
        self.assertEqual(response.context["total_count"], 3)
        self.assertEqual(response.context["verified_count"], 3)
        self.assertEqual(response.context["pending_count"], 0)
        self.assertContains(response, "В выбранном фильтре карточек нет.")
        self.assertContains(response, "Показать все")
        self.generate_cards_mock.assert_not_called()

    def test_empty_source_keeps_source_text_and_shows_empty_message(self):
        empty_source = Source.objects.create(
            title="Конспект без карточек",
            text="Исходный сохранённый текст.",
            generation_mode="demo",
        )

        response = self.client.get(self.detail_url(empty_source))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(list(response.context["cards"]), [])
        self.assertEqual(response.context["total_count"], 0)
        self.assertEqual(response.context["verified_count"], 0)
        self.assertEqual(response.context["pending_count"], 0)
        self.assertContains(response, "В этом конспекте пока нет карточек.")
        self.assertContains(response, "Исходный сохранённый текст.")
        self.generate_cards_mock.assert_not_called()

    def test_unknown_source_or_card_ids_return_404(self):
        unknown_source_id = self.source.pk + 10000
        unknown_card_id = max(card.pk for card in self.cards) + 10000

        self.assertEqual(
            self.client.get(
                reverse("source_detail", kwargs={"pk": unknown_source_id})
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(
                reverse(
                    "card_edit",
                    kwargs={
                        "source_pk": self.source.pk,
                        "card_pk": unknown_card_id,
                    },
                )
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(
                reverse("card_delete", kwargs={"pk": unknown_card_id})
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.post(
                reverse("card_review", kwargs={"pk": unknown_card_id}),
                {"action": "verify"},
            ).status_code,
            404,
        )
        self.generate_cards_mock.assert_not_called()
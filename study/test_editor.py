from unittest.mock import patch

from django.test import Client, TestCase
from django.urls import reverse

from .demo import DEMO_CARDS, DEMO_TEXT
from .models import Flashcard, Source


class CardEditorTests(TestCase):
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

    def detail_url(self, source=None, **query):
        source = source or self.source
        url = reverse("source_detail", kwargs={"pk": source.pk})
        if query:
            from urllib.parse import urlencode

            return f"{url}?{urlencode(query)}"
        return url

    def edit_url(self, card=None):
        card = card or self.cards[0]
        return reverse(
            "card_edit",
            kwargs={
                "source_pk": card.source_id,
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

    def test_edit_get_does_not_write(self):
        card = self.cards[0]
        before = (
            card.question,
            card.answer,
            card.source_quote,
            card.is_verified,
            card.source_id,
            card.position,
        )

        response = self.client.get(self.edit_url(card))

        self.assertEqual(response.status_code, 200)
        card.refresh_from_db()
        self.assertEqual(
            (
                card.question,
                card.answer,
                card.source_quote,
                card.is_verified,
                card.source_id,
                card.position,
            ),
            before,
        )
        self.generate_cards_mock.assert_not_called()

    def test_valid_edit_changes_card_and_resets_verified_status(self):
        card = self.cards[1]
        old_source_id = card.source_id
        old_position = card.position

        response = self.client.post(
            self.edit_url(card),
            self.valid_edit_data(
                card,
                question="Для чего нужен DNS?",
                answer="DNS помогает сопоставить имя сайта с IP-адресом.",
            ),
        )

        self.assertRedirects(response, self.detail_url())
        card.refresh_from_db()
        self.assertEqual(card.question, "Для чего нужен DNS?")
        self.assertEqual(card.answer, "DNS помогает сопоставить имя сайта с IP-адресом.")
        self.assertEqual(card.source_id, old_source_id)
        self.assertEqual(card.position, old_position)
        self.assertFalse(card.is_verified)
        self.generate_cards_mock.assert_not_called()

    def test_invalid_edit_keeps_values_and_does_not_write(self):
        card = self.cards[0]
        original = (card.question, card.answer, card.source_quote)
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
                    source_quote="Этой цитаты нет в исходном конспекте.",
                ),
                {"source_quote"},
            ),
        ]

        for name, data, expected_errors in cases:
            with self.subTest(case=name):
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
                    original,
                )

        self.generate_cards_mock.assert_not_called()

    def test_tampered_source_position_and_verified_fields_are_ignored(self):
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

    def test_delete_get_and_cancel_leave_card_in_database(self):
        card = self.cards[0]

        response = self.client.get(self.delete_url(card))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(Flashcard.objects.filter(pk=card.pk).exists())

        cancel_response = self.client.get(self.detail_url())
        self.assertEqual(cancel_response.status_code, 200)
        self.assertTrue(Flashcard.objects.filter(pk=card.pk).exists())
        self.assertTrue(Source.objects.filter(pk=self.source.pk).exists())
        self.assertEqual(self.source.cards.count(), 3)
        self.generate_cards_mock.assert_not_called()

    def test_delete_post_removes_one_card_only(self):
        card = self.cards[1]
        source_id = card.source_id
        other_ids = {self.cards[0].pk, self.cards[2].pk}

        response = self.client.post(self.delete_url(card))

        self.assertRedirects(
            response,
            reverse("source_detail", kwargs={"pk": source_id}),
        )
        self.assertFalse(Flashcard.objects.filter(pk=card.pk).exists())
        self.assertTrue(Source.objects.filter(pk=source_id).exists())
        remaining = Source.objects.get(pk=source_id).cards.order_by("position", "pk")
        self.assertEqual({item.pk for item in remaining}, other_ids)
        self.assertEqual(
            list(remaining.values_list("position", flat=True)),
            [1, 3],
        )
        self.generate_cards_mock.assert_not_called()

    def test_review_get_is_405_and_verify_reset_are_explicit(self):
        card = self.cards[0]

        response = self.client.get(self.review_url(card))
        self.assertEqual(response.status_code, 405)

        invalid_action = self.client.post(
            self.review_url(card),
            {"action": "toggle"},
        )
        self.assertEqual(invalid_action.status_code, 400)
        card.refresh_from_db()
        self.assertFalse(card.is_verified)

        first_verify = self.client.post(
            self.review_url(card),
            {"action": "verify"},
        )
        self.assertRedirects(first_verify, self.detail_url())
        card.refresh_from_db()
        self.assertTrue(card.is_verified)

        repeated_verify = self.client.post(
            self.review_url(card),
            {"action": "verify"},
        )
        self.assertRedirects(repeated_verify, self.detail_url())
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

    def test_post_without_csrf_is_rejected(self):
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

    def test_filters_use_only_this_source_and_show_whole_source_counts(self):
        other_source = Source.objects.create(
            title="Другой конспект",
            text=DEMO_TEXT,
            generation_mode="demo",
        )
        Flashcard.objects.create(
            source=other_source,
            position=1,
            question="Вопрос из другого конспекта",
            answer="Ответ",
            source_quote=DEMO_CARDS[0]["source_quote"],
            is_verified=True,
        )

        pending_response = self.client.get(self.detail_url(status="pending"))
        pending_cards = list(pending_response.context["cards"])
        self.assertEqual(
            {card.pk for card in pending_cards},
            {self.cards[0].pk, self.cards[2].pk},
        )
        self.assertTrue(all(card.source_id == self.source.pk for card in pending_cards))
        self.assertEqual(pending_response.context["total_count"], 3)
        self.assertEqual(pending_response.context["verified_count"], 1)
        self.assertEqual(pending_response.context["pending_count"], 2)

        verified_response = self.client.get(self.detail_url(status="verified"))
        verified_cards = list(verified_response.context["cards"])
        self.assertEqual([card.pk for card in verified_cards], [self.cards[1].pk])
        self.assertEqual(verified_response.context["total_count"], 3)
        self.assertEqual(verified_response.context["verified_count"], 1)
        self.assertEqual(verified_response.context["pending_count"], 2)

        all_response = self.client.get(self.detail_url(status="unknown"))
        self.assertEqual(
            {card.pk for card in all_response.context["cards"]},
            {card.pk for card in self.cards},
        )
        self.assertEqual(all_response.context["current_status"], "all")
        self.generate_cards_mock.assert_not_called()

    def test_empty_pending_filter_and_empty_source_render_messages(self):
        self.source.cards.update(is_verified=True)

        filtered_response = self.client.get(self.detail_url(status="pending"))
        self.assertEqual(list(filtered_response.context["cards"]), [])
        self.assertEqual(filtered_response.context["total_count"], 3)
        self.assertEqual(filtered_response.context["verified_count"], 3)
        self.assertEqual(filtered_response.context["pending_count"], 0)
        self.assertContains(filtered_response, "В выбранном фильтре карточек нет.")
        self.assertContains(filtered_response, "Показать все")

        empty_source = Source.objects.create(
            title="Конспект без карточек",
            text="Исходный сохранённый текст.",
            generation_mode="demo",
        )
        empty_response = self.client.get(self.detail_url(empty_source))
        self.assertEqual(list(empty_response.context["cards"]), [])
        self.assertEqual(empty_response.context["total_count"], 0)
        self.assertEqual(empty_response.context["verified_count"], 0)
        self.assertEqual(empty_response.context["pending_count"], 0)
        self.assertContains(empty_response, "В этом конспекте пока нет карточек.")
        self.assertContains(empty_response, "Исходный сохранённый текст.")
        self.generate_cards_mock.assert_not_called()

    def test_unknown_source_and_card_ids_return_404(self):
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
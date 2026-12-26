"""Synthetic text at the provider boundary. No credentials, data or network."""
import unittest

from llm_provider import redact


class Redaction(unittest.TestCase):
    def test_other_guests_and_inflections(self):
        for name in ('Марина Ли', 'даниил степанов', 'СЕМЁН ИЛЬИЧ БЕЛЫЙ', 'иванов иван иванович',
                     'ОКСАНУ БЕЛОВУ', 'Денису Карпову', 'АРТЁМ КИМ', 'Белова Оксана', 'Jane Doe'):
            with self.subTest(name=name):
                clean = redact('Запиши ' + name + ' на 2026-12-18 в 12:00')
                self.assertEqual(clean, 'Запиши [имя] на 2026-12-18 в 12:00')
                self.assertEqual(redact(clean), clean)

    def test_phone_and_email(self):
        for private in ('Лиза@пример.рф','guest+client@test.invalid','2026-12-18@example.invalid',
                        '+7 (999) 000 01 23', '+7·999·000·01·23', '8 999 000—01—23'):
            with self.subTest(private=private):
                clean = redact('Контакт ' + private + ', время 17.12.2026 в 12:00')
                self.assertIn('[', clean)
                self.assertIn('17.12.2026 в 12:00', clean)
                self.assertNotIn('@', clean)
                self.assertNotIn('999', clean)
                self.assertNotIn('Лиза', clean)

    def test_normal_questions_and_dates(self):
        for text in ('Сравни М1 и М2', 'Майя, когда у Стаса окно?', 'А у Максима?',
                     'Покажи Стаса', 'Покажи ВК', 'Сколько визитов Стаса за год?',
                     'Свободен ли Иван?', 'Кто сегодня и завтра в смене?', 'Есть ли Илья?',
                     'Сравни 17.12.2026 и 17.12.2025, с 11:00 до 15:30',
                     'Кто работает 2026-12-17 12:00 и 2026-12-18 14:30?',
                     'Сколько осталось без товаров?', 'ЗАПИШИ МЕНЯ НА СТРИЖКУ',
                     'Мужская стрижка', 'А если до 14:00?'):
            with self.subTest(text=text):
                self.assertEqual(redact(text), text)

    def test_contact_introductions(self):
        for phrase in ('ФИО: дамир ахмадов', 'Моё имя Илья', 'Меня зовут Гость Тестовый'):
            with self.subTest(text=phrase):
                self.assertEqual(redact(phrase), '[имя]')


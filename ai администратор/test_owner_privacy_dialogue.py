"""Offline tests of the owner dialogue boundary, with entirely fictional contacts."""
from datetime import datetime
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import test_club_acceptance as base
base._ensure_test_config()

import club_insights as ci
import owner_dialogue as od
import llm_provider


class PrivacyDialogue(unittest.TestCase):
    def setUp(self):
        self.yc = SimpleNamespace(company_id=ci.BRANCH)
        self.model = self._start(patch.object(llm_provider, 'complete',
            return_value=dict(role='assistant', content='Давай разберёмся.')))
        self._start(patch.object(od.db, 'get_setting', return_value='60'))
        self._start(patch.object(od, 'context_for', side_effect=lambda owner, d, q, omit:
                         dict(question=q, notes=[], history=[])))

    def _start(self, target):
        self.addCleanup(target.stop)
        return target.start()

    def ask(self, question, name='Лидин'):
        self.model.reset_mock()
        directory = SimpleNamespace(staff={}, day=datetime(2026,12,17).date(),
            now=datetime(2026,12,17,18,21,tzinfo=ci.TZ),
            data=dict(branch=ci.BRANCH, contacts={'1':[name,'','']}))
        return od.reply(self.yc, directory, 1, question, None)

    def test_screenshot_with_or_without_matching_guest(self):
        for word, contact in [('Лидин',''),('Лидин','Тест Лидин'),('лидин','Лидин'),('ЛИДИН','Лидин'),('ЛИДИН','')]:
            with self.subTest(word=word, contact=contact):
                result = self.ask(f'Кто {word} среди мастеров в этом месяце по количеству клиентов', contact)
                self.model.assert_called()
                question = self.model.call_args.args[0][-1]['content']
                self.assertEqual(question,'Кто среди мастеров в этом месяце по количеству клиентов')
                self.assertNotIn('лидин',str(self.model.call_args).casefold())
                self.assertNotIn('лидин',str(result).casefold())

    def test_normal_dialogue_uses_remaining_words_only(self):
        self.ask('Как улучшить сервис в салоне этим летом?', 'Сервис')
        self.assertEqual(self.model.call_args.args[0][-1]['content'],'Как улучшить в салоне этим летом?')
        self.ask('Кто лидер по количеству клиентов среди барберов?')
        self.assertEqual(self.model.call_args.args[0][-1]['content'],'Кто лидер по количеству клиентов среди барберов?')
        self.ask('Как сменить пароль в приложении?')
        self.assertEqual(self.model.call_args.args[0][-1]['content'],'Как сменить пароль в приложении?')

    def test_directory_stays_local(self):
        for q in ('Найди гостя «Лидин»', 'Клиент 4556', '+7 999 123-45-67'):
            result = self.ask(q)
            self.model.assert_not_called()
            self.assertTrue(result['directory_request']['private_search'])

    def test_private_details_do_not_reach_provider(self):
        for q in ('Кто Лидин?', 'Найди Лидин в моей базе', 'Как зовут клиента Лидин',
                  'Как часто Тимофей Лидин ходит на стрижку?', 'Кто Тимофей Лидин среди мастеров?',
                  'Сколько клиентов у мастеров, номер 4567?', 'Запомни Лидин как важного гостя',
                  'Какие услуги клиенту, a@example.org?', 'Какой прогноз, пароль: samplevalue',
                  'Проверь client_secret=examplePrivateValue', 'Проверь токен SecretValue',
                  'Запомни пароль ромашка'):
            with self.subTest(question=q):
                self.assertTrue(self.ask(q).get('private'))
                self.model.assert_not_called()

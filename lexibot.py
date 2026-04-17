#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
LexiBot - Терминологический бот для ВКонтакте (без PostgreSQL)
"""

import asyncio
import random
import os
import json
from typing import Dict, Any, Optional, List
from datetime import datetime

try:
    import vk_api
    from vk_api.bot_longpoll import VkBotLongPoll, VkBotEventType
    from vk_api.keyboard import VkKeyboard, VkKeyboardColor
    from dotenv import load_dotenv
except ImportError as e:
    print(f"Ошибка импорта: {e}")
    exit(1)

load_dotenv()

VK_TOKEN = os.getenv('VK_TOKEN', '')
GROUP_ID = int(os.getenv('GROUP_ID', '0'))

if not VK_TOKEN or GROUP_ID == 0:
    print("Ошибка: заполните VK_TOKEN и GROUP_ID в .env")
    exit(1)

DATA_DIR = "data"
TERMS_FILE = os.path.join(DATA_DIR, "terms.json")
USERS_FILE = os.path.join(DATA_DIR, "users.json")

os.makedirs(DATA_DIR, exist_ok=True)

class Database:
    def __init__(self):
        self.terms = {}
        self.users = {}
        self._load_data()

    def _load_data(self):
        if os.path.exists(TERMS_FILE):
            with open(TERMS_FILE, 'r', encoding='utf-8') as f:
                self.terms = {int(k): v for k, v in json.load(f).items()}
        else:
            self._init_default_terms()

        if os.path.exists(USERS_FILE):
            with open(USERS_FILE, 'r', encoding='utf-8') as f:
                self.users = {int(k): v for k, v in json.load(f).items()}
        else:
            self.users = {}

    def _save_terms(self):
        with open(TERMS_FILE, 'w', encoding='utf-8') as f:
            json.dump(self.terms, f, ensure_ascii=False, indent=2)

    def _save_users(self):
        with open(USERS_FILE, 'w', encoding='utf-8') as f:
            json.dump(self.users, f, ensure_ascii=False, indent=2)

    def _init_default_terms(self):
        default_terms = {
            1: {'id': 1, 'term': 'исковая давность', 'definition': 'Срок для защиты права по иску.', 'subject': 'Право', 'source': 'ГК РФ'},
            2: {'id': 2, 'term': 'митохондрия', 'definition': 'Энергетическая станция клетки.', 'subject': 'Биология', 'source': 'Учебник'},
            3: {'id': 3, 'term': 'алгоритм', 'definition': 'Последовательность действий для решения задачи.', 'subject': 'Информатика', 'source': 'Учебник'},
            4: {'id': 4, 'term': 'презумпция невиновности', 'definition': 'Обвиняемый невиновен, пока вина не доказана.', 'subject': 'Право', 'source': 'Конституция'},
            5: {'id': 5, 'term': 'фотосинтез', 'definition': 'Превращение света в энергию у растений.', 'subject': 'Биология', 'source': 'Учебник'},
            6: {'id': 6, 'term': 'компиляция', 'definition': 'Преобразование кода в машинный язык.', 'subject': 'Информатика', 'source': 'Учебник'},
        }
        self.terms = default_terms
        self._save_terms()

    async def connect(self):
        print("✅ Хранилище данных готово (JSON)")

    async def get_term(self, term: str) -> Optional[Dict]:
        term_lower = term.lower()
        for t in self.terms.values():
            if t['term'].lower() == term_lower:
                return t.copy()
        return None

    async def search_terms(self, query: str, limit=5) -> List[Dict]:
        query_lower = query.lower()
        results = []
        for t in self.terms.values():
            if query_lower in t['term'].lower():
                results.append({'term': t['term'], 'definition': t['definition'], 'subject': t.get('subject', '')})
                if len(results) >= limit:
                    break
        return results

    async def get_all_terms(self, limit=100) -> List[Dict]:
        return list(self.terms.values())[:limit]

    async def get_random_term(self, subject=None) -> Optional[Dict]:
        terms = list(self.terms.values())
        if subject:
            terms = [t for t in terms if t.get('subject') == subject]
        if not terms:
            return None
        return random.choice(terms).copy()

    async def get_user(self, vk_id: int) -> Dict:
        if vk_id not in self.users:
            self.users[vk_id] = {'vk_id': vk_id, 'favorites': [], 'quiz_score': 0, 'quiz_taken': 0}
            self._save_users()
        return self.users[vk_id].copy()

    async def add_favorite(self, vk_id: int, term_id: int) -> bool:
        user = await self.get_user(vk_id)
        if term_id not in user['favorites']:
            user['favorites'].append(term_id)
            self.users[vk_id] = user
            self._save_users()
            return True
        return False

    async def remove_favorite(self, vk_id: int, term_id: int) -> bool:
        user = await self.get_user(vk_id)
        if term_id in user['favorites']:
            user['favorites'].remove(term_id)
            self.users[vk_id] = user
            self._save_users()
            return True
        return False

    async def get_favorites(self, vk_id: int) -> List[Dict]:
        user = await self.get_user(vk_id)
        return [self.terms[tid].copy() for tid in user['favorites'] if tid in self.terms]

    async def get_term_by_id(self, term_id: int) -> Optional[Dict]:
        return self.terms.get(term_id, {}).copy() if term_id in self.terms else None

    async def update_quiz_score(self, vk_id: int, score: int, total: int):
        user = await self.get_user(vk_id)
        user['quiz_score'] = user.get('quiz_score', 0) + score
        user['quiz_taken'] = user.get('quiz_taken', 0) + 1
        self.users[vk_id] = user
        self._save_users()

    async def get_term_count(self, subject=None) -> int:
        if subject:
            return len([t for t in self.terms.values() if t.get('subject') == subject])
        return len(self.terms)

    async def save_search(self, vk_id: int, term: str):
        pass

db = Database()

class Quiz:
    def __init__(self, user_id: int):
        self.user_id = user_id
        self.questions = []
        self.current = 0
        self.score = 0
        self.total = 0

    async def generate(self, subject=None):
        terms = await db.get_all_terms(100)
        if len(terms) < 5:
            return False
        if subject:
            terms = [t for t in terms if t.get('subject') == subject]
            if len(terms) < 5:
                terms = await db.get_all_terms(100)
        selected = random.sample(terms, min(5, len(terms)))
        for t in selected:
            correct = t['term']
            others = [x['term'] for x in terms if x['term'] != correct]
            wrong = random.sample(others, min(3, len(others)))
            while len(wrong) < 3:
                wrong.append("???")
            opts = [correct] + wrong
            random.shuffle(opts)
            self.questions.append({'definition': t['definition'], 'correct': correct, 'options': opts})
        self.total = len(self.questions)
        return self.total >= 3

    def current_q(self):
        return self.questions[self.current] if self.current < self.total else None

    def check(self, answer):
        q = self.current_q()
        return q and answer.lower().strip() == q['correct'].lower().strip()

    def next(self):
        self.current += 1

    def add_score(self):
        self.score += 1

    def finished(self):
        return self.current >= self.total

    def result(self, interrupted=False):
        pct = (self.score / self.total * 100) if self.total else 0
        msg = "🛑 *Тест прерван!*\n\n" if interrupted else "🏆 *Тест завершен!*\n\n"
        msg += f"📊 *Результат:* {self.score}/{self.total} ({pct:.0f}%)\n"
        if interrupted and self.current > 0:
            msg += f"📌 *Пройдено:* {self.current}/{self.total}\n\n"
        if pct >= 80:
            msg += "🎉 Отлично!"
        elif pct >= 60:
            msg += "👍 Хорошо!"
        elif self.current > 0:
            msg += "📚 Нужно повторить!"
        else:
            msg += "💡 Пройдите тест до конца!"
        return msg

class LexiBot:
    def __init__(self):
        self.vk = vk_api.VkApi(token=VK_TOKEN).get_api()
        self.lp = VkBotLongPoll(vk_api.VkApi(token=VK_TOKEN), GROUP_ID)
        self.quizzes = {}

    def send(self, user_id, text, keyboard=None):
        params = {'user_id': user_id, 'message': text, 'random_id': random.randint(1, 2**31)}
        if keyboard:
            params['keyboard'] = keyboard.get_keyboard()
        try:
            self.vk.messages.send(**params)
        except Exception as e:
            print(f"Ошибка: {e}")

    def main_kb(self):
        kb = VkKeyboard(one_time=False)
        kb.add_button('🔍 Поиск', VkKeyboardColor.PRIMARY)
        kb.add_button('🎲 Случайный', VkKeyboardColor.POSITIVE)
        kb.add_line()
        kb.add_button('📚 Избранное', VkKeyboardColor.PRIMARY)
        kb.add_button('📖 Предметы', VkKeyboardColor.PRIMARY)
        kb.add_line()
        kb.add_button('📝 Тест', VkKeyboardColor.POSITIVE)
        kb.add_button('❓ Помощь', VkKeyboardColor.SECONDARY)
        return kb

    def quiz_kb(self, options):
        kb = VkKeyboard(one_time=True)
        for i, opt in enumerate(options):
            if i % 2 == 0 and i > 0:
                kb.add_line()
            kb.add_button(opt, VkKeyboardColor.PRIMARY)
        kb.add_line()
        kb.add_button('❌ Завершить', VkKeyboardColor.NEGATIVE)
        return kb

    def term_kb(self, term_id, in_favorites=False):
        kb = VkKeyboard(one_time=False, inline=True)
        if in_favorites:
            kb.add_button(f'❌ Удалить {term_id}', VkKeyboardColor.NEGATIVE)
        else:
            kb.add_button(f'⭐ В избранное {term_id}', VkKeyboardColor.POSITIVE)
        return kb

    def subject_kb(self):
        kb = VkKeyboard(one_time=True)
        for s in ['📘 Право', '🧬 Биология', '💻 Информатика']:
            kb.add_button(s, VkKeyboardColor.PRIMARY)
        kb.add_line()
        kb.add_button('🔄 Все', VkKeyboardColor.POSITIVE)
        kb.add_button('🔙 Назад', VkKeyboardColor.SECONDARY)
        return kb

    def format_term(self, t):
        term = t['term'].title()
        subj_emoji = {'Право': '📘', 'Биология': '🧬', 'Информатика': '💻'}.get(t.get('subject'), '📚')
        msg = f"📖 *{term}*\n{subj_emoji} *{t.get('subject', 'Общее')}*\n\n📋 {t.get('definition', '—')}\n"
        if t.get('simple_definition'):
            msg += f"\n✨ Простыми словами: {t['simple_definition']}"
        if t.get('example'):
            msg += f"\n\n📌 Пример: {t['example']}"
        msg += f"\n\n🔗 {t.get('source', 'LexiBot')}"
        return msg

    async def handle_search(self, user_id, query):
        term = await db.get_term(query.lower())
        if term:
            await db.save_search(user_id, query)
            user = await db.get_user(user_id)
            in_fav = term['id'] in user.get('favorites', [])
            self.send(user_id, self.format_term(term), self.term_kb(term['id'], in_fav))
        else:
            similar = await db.search_terms(query)
            if similar:
                msg = f"❌ *«{query}»* не найден.\n\n🔍 Возможно, вы искали:\n" + \
                      "\n".join(f"• {t['term'].title()} ({t['subject']})" for t in similar)
                self.send(user_id, msg, self.main_kb())
            else:
                self.send(user_id, f"❌ Термин *«{query}»* не найден.", self.main_kb())

    async def handle_favorites(self, user_id):
        favs = await db.get_favorites(user_id)
        if not favs:
            self.send(user_id, "📭 *У вас пока нет избранных терминов.*", self.main_kb())
            return
        msg = "📚 *Избранные термины:*\n\n"
        for i, t in enumerate(favs, 1):
            msg += f"{i}. *{t['term'].title()}* ({t.get('subject', '—')})\n"
        self.send(user_id, msg, self.main_kb())

    async def handle_favorite_action(self, user_id, text):
        if text.startswith('⭐ В избранное'):
            term_id = int(text.split()[-1])
            if await db.add_favorite(user_id, term_id):
                term = await db.get_term_by_id(term_id)
                self.send(user_id, f"✅ *{term['term'].title()}* добавлен в избранное!", self.main_kb())
        elif text.startswith('❌ Удалить'):
            term_id = int(text.split()[-1])
            if await db.remove_favorite(user_id, term_id):
                self.send(user_id, f"🗑 Термин удалён из избранного.", self.main_kb())

    async def handle_random(self, user_id, subject=None):
        term = await db.get_random_term(subject)
        if term:
            user = await db.get_user(user_id)
            in_fav = term['id'] in user.get('favorites', [])
            self.send(user_id, self.format_term(term), self.term_kb(term['id'], in_fav))
        else:
            self.send(user_id, "😔 Нет терминов по этой теме.", self.main_kb())

    async def handle_quiz_start(self, user_id, subject=None):
        q = Quiz(user_id)
        if not await q.generate(subject):
            self.send(user_id, "😔 Недостаточно терминов для теста.", self.main_kb())
            return
        self.quizzes[user_id] = q
        qq = q.current_q()
        self.send(user_id, f"📝 *Вопрос 1/{q.total}*\n\n{qq['definition']}", self.quiz_kb(qq['options']))

    async def handle_quiz_answer(self, user_id, answer):
        q = self.quizzes.get(user_id)
        if not q:
            return
        if answer == '❌ Завершить':
            await db.update_quiz_score(user_id, q.score, q.current)
            self.send(user_id, q.result(interrupted=True), self.main_kb())
            del self.quizzes[user_id]
            return
        if q.check(answer):
            q.add_score()
            self.send(user_id, f"✅ Верно!")
        else:
            self.send(user_id, f"❌ Неверно! Правильно: {q.current_q()['correct']}")
        q.next()
        if q.finished():
            await db.update_quiz_score(user_id, q.score, q.total)
            self.send(user_id, q.result(), self.main_kb())
            del self.quizzes[user_id]
        else:
            qq = q.current_q()
            self.send(user_id, f"📝 *Вопрос {q.current+1}/{q.total}*\n\n{qq['definition']}", self.quiz_kb(qq['options']))

    async def run(self):
        await db.connect()
        print(f"🤖 LexiBot запущен | Терминов: {await db.get_term_count()}")
        for event in self.lp.listen():
            if event.type == VkBotEventType.MESSAGE_NEW:
                user_id = event.obj.message['from_id']
                text = event.obj.message.get('text', '').strip()
                if user_id in self.quizzes:
                    await self.handle_quiz_answer(user_id, text)
                    continue
                if text.startswith('⭐') or text.startswith('❌ Удалить'):
                    await self.handle_favorite_action(user_id, text)
                    continue
                if text in ('/start', '🏠 Главное меню'):
                    cnt = await db.get_term_count()
                    self.send(user_id, f"👋 *LexiBot*\n📚 {cnt} терминов", self.main_kb())
                elif text == '🔍 Поиск':
                    self.send(user_id, "✏️ Введите термин:", self.main_kb())
                elif text == '🎲 Случайный':
                    await self.handle_random(user_id)
                elif text == '📚 Избранное':
                    await self.handle_favorites(user_id)
                elif text == '📖 Предметы':
                    self.send(user_id, "📚 Выберите предмет:", self.subject_kb())
                elif text in ['📘 Право', '🧬 Биология', '💻 Информатика']:
                    subj = {'📘 Право': 'Право', '🧬 Биология': 'Биология', '💻 Информатика': 'Информатика'}[text]
                    await self.handle_random(user_id, subj)
                elif text == '🔄 Все':
                    await self.handle_random(user_id)
                elif text == '🔙 Назад':
                    self.send(user_id, "🏠 Главное меню", self.main_kb())
                elif text == '📝 Тест':
                    await self.handle_quiz_start(user_id)
                elif text in ('❓ Помощь', '/help'):
                    self.send(user_id, "🔍 Поиск\n🎲 Случайный\n📚 Избранное\n📝 Тест", self.main_kb())
                elif text and not text.startswith('/'):
                    await self.handle_search(user_id, text)

async def main():
    bot = LexiBot()
    await bot.run()

if __name__ == '__main__':
    if not os.path.exists('.env'):
        with open('.env', 'w') as f:
            f.write("VK_TOKEN=ваш_токен\nGROUP_ID=123456789")
        print("📄 Создан .env. Заполните его!")
        exit(0)
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n👋 Бот остановлен")
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
LexiBot - Терминологический бот для ВКонтакте
С функциями: поиск, тест, избранное
"""

import asyncio
import random
import os
from typing import Dict, Any, Optional, List
from datetime import datetime

try:
    import vk_api
    from vk_api.bot_longpoll import VkBotLongPoll, VkBotEventType
    from vk_api.keyboard import VkKeyboard, VkKeyboardColor
    import asyncpg
    from dotenv import load_dotenv
except ImportError as e:
    print(f"Ошибка импорта: {e}. Установите: pip install vk-api asyncpg python-dotenv")
    exit(1)

load_dotenv()

# ============================================================
# КОНФИГУРАЦИЯ
# ============================================================
VK_TOKEN = os.getenv('VK_TOKEN', '')
GROUP_ID = int(os.getenv('GROUP_ID', '0'))
DB_CONFIG = {
    'host': os.getenv('DB_HOST', 'localhost'),
    'port': os.getenv('DB_PORT', '5432'),
    'user': os.getenv('DB_USER', 'postgres'),
    'password': os.getenv('DB_PASSWORD', ''),
    'database': os.getenv('DB_NAME', 'lexibot')
}

if not VK_TOKEN or GROUP_ID == 0:
    print("Ошибка: заполните VK_TOKEN и GROUP_ID в .env")
    exit(1)


# ============================================================
# БАЗА ДАННЫХ
# ============================================================
class Database:
    def __init__(self):
        self.pool = None

    async def connect(self):
        self.pool = await asyncpg.create_pool(**DB_CONFIG, min_size=1, max_size=10)
        await self._init_tables()

    async def _init_tables(self):
        async with self.pool.acquire() as conn:
            await conn.execute('''
                CREATE TABLE IF NOT EXISTS terms (
                    id SERIAL PRIMARY KEY, term VARCHAR(255) UNIQUE NOT NULL,
                    definition TEXT NOT NULL, simple_definition TEXT, etymology TEXT,
                    example TEXT, subject VARCHAR(50), related_terms TEXT[], source VARCHAR(255)
                );
                CREATE TABLE IF NOT EXISTS users (
                    id SERIAL PRIMARY KEY, vk_id BIGINT UNIQUE NOT NULL,
                    favorites INTEGER[] DEFAULT '{}', quiz_score INTEGER DEFAULT 0,
                    quiz_taken INTEGER DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS search_history (
                    id SERIAL PRIMARY KEY, user_id INTEGER REFERENCES users(id),
                    term VARCHAR(255), searched_at TIMESTAMP DEFAULT NOW()
                );
            ''')
            # Добавляем недостающие столбцы
            await conn.execute('''
                DO $$ BEGIN
                    IF NOT EXISTS (SELECT 1 FROM information_schema.columns 
                                   WHERE table_name='users' AND column_name='favorites') THEN
                        ALTER TABLE users ADD COLUMN favorites INTEGER[] DEFAULT '{}';
                    END IF;
                    IF NOT EXISTS (SELECT 1 FROM information_schema.columns 
                                   WHERE table_name='users' AND column_name='quiz_taken') THEN
                        ALTER TABLE users ADD COLUMN quiz_taken INTEGER DEFAULT 0;
                    END IF;
                END $$;
            ''')
        print("✅ База данных готова")

    async def get_term(self, term: str) -> Optional[Dict]:
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow('SELECT * FROM terms WHERE term = $1', term.lower())
            return dict(row) if row else None

    async def search_terms(self, query: str, limit=5) -> List[Dict]:
        async with self.pool.acquire() as conn:
            rows = await conn.fetch('SELECT term, definition, subject FROM terms WHERE term ILIKE $1 LIMIT $2', f'%{query}%', limit)
            return [dict(r) for r in rows]

    async def get_all_terms(self, limit=100) -> List[Dict]:
        async with self.pool.acquire() as conn:
            rows = await conn.fetch('SELECT * FROM terms LIMIT $1', limit)
            return [dict(r) for r in rows]

    async def get_random_term(self, subject=None) -> Optional[Dict]:
        async with self.pool.acquire() as conn:
            if subject:
                row = await conn.fetchrow('SELECT * FROM terms WHERE subject = $1 ORDER BY RANDOM() LIMIT 1', subject)
            else:
                row = await conn.fetchrow('SELECT * FROM terms ORDER BY RANDOM() LIMIT 1')
            return dict(row) if row else None

    async def get_user(self, vk_id: int) -> Dict:
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow('SELECT * FROM users WHERE vk_id = $1', vk_id)
            if not row:
                await conn.execute('INSERT INTO users (vk_id) VALUES ($1)', vk_id)
                row = await conn.fetchrow('SELECT * FROM users WHERE vk_id = $1', vk_id)
            return dict(row)

    async def add_favorite(self, vk_id: int, term_id: int) -> bool:
        async with self.pool.acquire() as conn:
            user = await self.get_user(vk_id)
            favs = user.get('favorites', [])
            if term_id not in favs:
                favs.append(term_id)
                await conn.execute('UPDATE users SET favorites = $1 WHERE vk_id = $2', favs, vk_id)
                return True
            return False

    async def remove_favorite(self, vk_id: int, term_id: int) -> bool:
        async with self.pool.acquire() as conn:
            user = await self.get_user(vk_id)
            favs = user.get('favorites', [])
            if term_id in favs:
                favs.remove(term_id)
                await conn.execute('UPDATE users SET favorites = $1 WHERE vk_id = $2', favs, vk_id)
                return True
            return False

    async def get_favorites(self, vk_id: int) -> List[Dict]:
        async with self.pool.acquire() as conn:
            user = await self.get_user(vk_id)
            favs = user.get('favorites', [])
            if not favs:
                return []
            rows = await conn.fetch('SELECT * FROM terms WHERE id = ANY($1::int[])', favs)
            return [dict(r) for r in rows]

    async def get_term_by_id(self, term_id: int) -> Optional[Dict]:
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow('SELECT * FROM terms WHERE id = $1', term_id)
            return dict(row) if row else None

    async def update_quiz_score(self, vk_id: int, score: int, total: int):
        async with self.pool.acquire() as conn:
            user = await self.get_user(vk_id)
            await conn.execute('UPDATE users SET quiz_score = $1, quiz_taken = $2 WHERE vk_id = $3',
                               user.get('quiz_score', 0) + score, user.get('quiz_taken', 0) + 1, vk_id)

    async def get_term_count(self, subject=None) -> int:
        async with self.pool.acquire() as conn:
            if subject:
                row = await conn.fetchrow('SELECT COUNT(*) FROM terms WHERE subject = $1', subject)
            else:
                row = await conn.fetchrow('SELECT COUNT(*) FROM terms')
            return row['count'] if row else 0

    async def save_search(self, vk_id: int, term: str):
        async with self.pool.acquire() as conn:
            user = await self.get_user(vk_id)
            await conn.execute('INSERT INTO search_history (user_id, term) VALUES ($1, $2)', user['id'], term)


db = Database()


# ============================================================
# ТЕСТ
# ============================================================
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


# ============================================================
# ОСНОВНОЙ БОТ
# ============================================================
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
            self.send(user_id, "📭 *У вас пока нет избранных терминов.*\n\n💡 Чтобы добавить, нажмите ⭐ под определением.", self.main_kb())
            return
        msg = "📚 *Избранные термины:*\n\n"
        for i, t in enumerate(favs, 1):
            msg += f"{i}. *{t['term'].title()}* ({t.get('subject', '—')})\n"
        msg += "\n💡 Нажмите ❌ Удалить под термином, чтобы убрать из избранного."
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
        self.send(user_id, f"📝 *Вопрос 1/{q.total}*\n\n{qq['definition']}\n\nВыберите ответ:", self.quiz_kb(qq['options']))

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
            self.send(user_id, f"📝 *Вопрос {q.current+1}/{q.total}*\n\n{qq['definition']}\n\nВыберите ответ:", self.quiz_kb(qq['options']))

    async def run(self):
        await db.connect()
        await self.load_terms()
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
                    self.send(user_id, f"👋 *LexiBot*\n📚 {cnt} терминов\n🔍 Введи термин или используй кнопки!", self.main_kb())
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
                    self.send(user_id, "🔍 Поиск термина\n🎲 Случайный термин\n📚 Избранное\n📝 Тест\n📖 Предметы", self.main_kb())
                elif text and not text.startswith('/'):
                    await self.handle_search(user_id, text)

    async def load_terms(self):
        if await db.get_term_count() > 0:
            return
        terms = [
            {'term': 'исковая давность', 'definition': 'Срок для защиты права по иску.', 'subject': 'Право', 'source': 'ГК РФ'},
            {'term': 'митохондрия', 'definition': 'Энергетическая станция клетки.', 'subject': 'Биология', 'source': 'Учебник'},
            {'term': 'алгоритм', 'definition': 'Последовательность действий для решения задачи.', 'subject': 'Информатика', 'source': 'Учебник'},
            {'term': 'презумпция невиновности', 'definition': 'Обвиняемый невиновен, пока вина не доказана.', 'subject': 'Право', 'source': 'Конституция'},
            {'term': 'фотосинтез', 'definition': 'Превращение света в энергию у растений.', 'subject': 'Биология', 'source': 'Учебник'},
            {'term': 'компиляция', 'definition': 'Преобразование кода в машинный язык.', 'subject': 'Информатика', 'source': 'Учебник'},
        ]
        for t in terms:
            await db.add_term(t)


async def main():
    bot = LexiBot()
    await bot.run()

if __name__ == '__main__':
    if not os.path.exists('.env'):
        with open('.env', 'w') as f:
            f.write("VK_TOKEN=ваш_токен\nGROUP_ID=123456789\nDB_HOST=localhost\nDB_PORT=5432\nDB_USER=postgres\nDB_PASSWORD=пароль\nDB_NAME=lexibot")
        print("📄 Создан .env. Заполните его!")
        exit(0)
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n👋 Бот остановлен")
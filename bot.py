import os
from dotenv import load_dotenv
load_dotenv()

import logging
import sqlite3
from datetime import datetime
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    filters,
    ContextTypes,
    CallbackQueryHandler,
)
import openai
from pypdf import PdfReader
import io

# Настройка логирования
logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
    handlers=[
        logging.FileHandler("bot.log"),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger(__name__)

# API ключи берём из .env
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")

# Инициализация OpenAI
openai.api_key = OPENAI_API_KEY

# Словарь для хранения контекста документов
document_context = {}

# Инициализация базы данных
def init_db():
    conn = sqlite3.connect('bot_database.db')
    cursor = conn.cursor()
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            message TEXT NOT NULL,
            response TEXT,
            message_type TEXT DEFAULT 'text',
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    conn.commit()
    conn.close()
    logger.info("База данных инициализирована")

# Сохранение сообщения в базу
def save_message(user_id, message, response, message_type='text'):
    conn = sqlite3.connect('bot_database.db')
    cursor = conn.cursor()
    cursor.execute(
        "INSERT INTO messages (user_id, message, response, message_type, timestamp) VALUES (?, ?, ?, ?, ?)",
        (user_id, message, response, message_type, datetime.now())
    )
    conn.commit()
    conn.close()

# Получение истории сообщений
def get_history(user_id, limit=5):
    conn = sqlite3.connect('bot_database.db')
    cursor = conn.cursor()
    cursor.execute(
        "SELECT message, response, message_type FROM messages WHERE user_id = ? ORDER BY timestamp DESC LIMIT ?",
        (user_id, limit)
    )
    history = cursor.fetchall()
    conn.close()
    return history[::-1]  # Возвращаем в хронологическом порядке

# Генерация ответа от OpenAI
async def generate_response(prompt, history=None, context=""):
    from openai import OpenAI
    client = OpenAI(api_key=OPENAI_API_KEY)
    
    messages = [
        {"role": "system", "content": "Ты полезный ассистент. Отвечай на русском языке."}
    ]
    
    # Добавление контекста если есть
    if context:
        messages.append({"role": "system", "content": f"Контекст: {context}"})
    
    # Добавление истории в сообщения
    if history:
        for user_msg, bot_msg, _ in history:
            messages.append({"role": "user", "content": user_msg})
            if bot_msg:  # Может быть None для новых сообщений
                messages.append({"role": "assistant", "content": bot_msg})
    
    # Добавление текущего запроса
    messages.append({"role": "user", "content": prompt})
    
    try:
        response = client.chat.completions.create(
            model="gpt-3.5-turbo",
            messages=messages,
            max_tokens=800,
            temperature=0.7
        )
        return response.choices[0].message.content.strip()
    except Exception as e:
        logger.error(f"Ошибка OpenAI: {e}")
        return "Произошла ошибка при генерации ответа. Пожалуйста, попробуйте позже."

# Извлечение текста из PDF
async def extract_text_from_pdf(file_bytes):
    try:
        reader = PdfReader(io.BytesIO(file_bytes))
        text = ""
        # Извлекаем текст из первых 20 страниц (чтобы не превысить лимиты)
        for i, page in enumerate(reader.pages[:20]):
            if i >= 20:
                break
            text += page.extract_text() + "\n"
        return text
    except Exception as e:
        logger.error(f"Ошибка при чтении PDF: {e}")
        return None

# Распознавание голосовых сообщений
async def transcribe_voice(voice_file):
    from openai import OpenAI
    client = OpenAI(api_key=OPENAI_API_KEY)
    
    try:
        with open(voice_file.name, "rb") as audio_file:
            transcript = client.audio.transcriptions.create(
                model="whisper-1", 
                file=audio_file
            )
        return transcript.text
    except Exception as e:
        logger.error(f"Ошибка распознавания голоса: {e}")
        return None

# Команда /start
async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    keyboard = [
        [
            InlineKeyboardButton("🧹 Очистить историю", callback_data="clear"),
            InlineKeyboardButton("ℹ️ Помощь", callback_data="help")
        ]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await update.message.reply_text(
        f"👋 Привет, {update.effective_user.first_name}!\n\n"
        "Я умный бот-ассистент с AI и памятью. Я могу:\n"
        "• Отвечать на вопросы с учётом истории диалога\n"
        "• Читать PDF-документы и отвечать на вопросы по ним\n"
        "• Распознавать голосовые сообщения\n\n"
        "Просто напишите мне что-нибудь или отправьте PDF-файл!",
        reply_markup=reply_markup
    )

# Команда /clear для очистки истории
async def clear_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    conn = sqlite3.connect('bot_database.db')
    cursor = conn.cursor()
    cursor.execute("DELETE FROM messages WHERE user_id = ?", (user_id,))
    conn.commit()
    conn.close()
    
    # Очищаем контекст документов
    if user_id in document_context:
        del document_context[user_id]
    
    await update.message.reply_text("✅ История диалога очищена!")

# Команда /help
async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "🔍 <b>Как пользоваться ботом:</b>\n\n"
        "• Просто напишите сообщение для обычного диалога\n"
        "• Отправьте PDF-файл, чтобы я мог его прочитать\n"
        "• Отправьте голосовое сообщение для распознавания\n"
        "• /clear - очистить историю диалога\n"
        "• /help - показать это сообщение\n\n"
        "Бот запоминает историю диалога и учитывает контекст.",
        parse_mode='HTML'
    )

# Обработка нажатий на кнопки
async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    
    if query.data == "clear":
        user_id = update.effective_user.id
        conn = sqlite3.connect('bot_database.db')
        cursor = conn.cursor()
        cursor.execute("DELETE FROM messages WHERE user_id = ?", (user_id,))
        conn.commit()
        conn.close()
        
        # Очищаем контекст документов
        if user_id in document_context:
            del document_context[user_id]
        
        await query.edit_message_text("✅ История диалога очищена!")
    
    elif query.data == "help":
        await query.edit_message_text(
            "🔍 <b>Как пользоваться ботом:</b>\n\n"
            "• Просто напишите сообщение для обычного диалога\n"
            "• Отправьте PDF-файл, чтобы я мог его прочитать\n"
            "• Отправьте голосовое сообщение для распознавания\n"
            "• /clear - очистить историю диалога\n"
            "• /help - показать это сообщение\n\n"
            "Бот запоминает историю диалога и учитывает контекст.",
            parse_mode='HTML'
        )

# Обработка текстовых сообщений
async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    # Проверка на наличие сообщения
    if not update.message:
        return
    
    # Проверка на наличие текста
    if not hasattr(update.message, 'text') or not update.message.text:
        await update.message.reply_text(
            "Я понимаю только текст, PDF-документы и голосовые сообщения."
        )
        return
    
    user_id = update.effective_user.id
    message_text = update.message.text
    
    # Индикатор набора сообщения
    await context.bot.send_chat_action(chat_id=update.effective_chat.id, action="typing")
    
    # Получаем историю чата
    history = get_history(user_id)
    
    # Получаем контекст документа, если есть
    doc_context = document_context.get(user_id, "")
    
    # Генерируем ответ
    response = await generate_response(message_text, history, doc_context)
    
    # Сохраняем сообщение и ответ
    save_message(user_id, message_text, response)
    
    # Отправляем ответ
    await update.message.reply_text(response)

# Обработка PDF-документов
async def handle_document(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    document = update.message.document
    
    # Проверяем, что это PDF-файл
    if not document.file_name.lower().endswith('.pdf'):
        await update.message.reply_text("❌ Пожалуйста, отправьте файл в формате PDF.")
        return
    
    # Сообщаем, что начали обработку
    status_message = await update.message.reply_text("📄 Читаю PDF-документ...")
    
    try:
        # Скачиваем файл
        file = await context.bot.get_file(document.file_id)
        pdf_bytes = io.BytesIO()
        await file.download_to_memory(pdf_bytes)
        pdf_bytes.seek(0)
        
        # Извлекаем текст
        pdf_text = await extract_text_from_pdf(pdf_bytes.read())
        
        if not pdf_text or len(pdf_text) < 10:
            await status_message.edit_text("❌ Не удалось извлечь текст из PDF. Возможно файл защищен или содержит только изображения.")
            return
        
        # Сохраняем контекст документа
        document_context[user_id] = pdf_text[:8000]  # Ограничиваем размер контекста
        
        # Сохраняем в историю
        summary_prompt = "Это PDF-документ. Кратко опиши его содержание в 2-3 предложениях."
        summary = await generate_response(summary_prompt, [], pdf_text[:5000])
        save_message(user_id, f"[Загружен PDF: {document.file_name}]", summary, "pdf")
        
        # Отвечаем пользователю
        await status_message.edit_text(
            f"✅ PDF-документ успешно прочитан!\n\n"
            f"📝 <b>Краткое содержание:</b>\n{summary}\n\n"
            "Теперь вы можете задавать вопросы по содержимому документа.",
            parse_mode='HTML'
        )
    
    except Exception as e:
        logger.error(f"Ошибка при обработке PDF: {e}")
        await status_message.edit_text("❌ Произошла ошибка при обработке документа.")

# Обработка голосовых сообщений
async def handle_voice(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    voice = update.message.voice
    
    # Сообщаем о начале обработки
    status_message = await update.message.reply_text("🎤 Распознаю голосовое сообщение...")
    
    try:
        # Скачиваем файл
        file = await context.bot.get_file(voice.file_id)
        voice_bytes = io.BytesIO()
        await file.download_to_memory(voice_bytes)
        voice_bytes.seek(0)
        
        # Распознаем речь
        text = await transcribe_voice(voice_bytes)
        
        if not text:
            await status_message.edit_text("❌ Не удалось распознать речь. Пожалуйста, попробуйте еще раз.")
            return
        
        # Сообщаем о результате
        await status_message.edit_text(f"🗣 <b>Распознанный текст:</b>\n{text}", parse_mode='HTML')
        
        # Генерируем ответ
        await context.bot.send_chat_action(chat_id=update.effective_chat.id, action="typing")
        
        # Получаем историю и контекст
        history = get_history(user_id)
        doc_context = document_context.get(user_id, "")
        
        # Генерируем ответ
        response = await generate_response(text, history, doc_context)
        
        # Сохраняем в историю
        save_message(user_id, text, response, "voice")
        
        # Отправляем ответ
        await update.message.reply_text(response)
    
    except Exception as e:
        logger.error(f"Ошибка при обработке голосового сообщения: {e}")
        await status_message.edit_text("❌ Произошла ошибка при обработке голосового сообщения.")

# Обработка ошибок
async def error_handler(update, context):
    logger.error(f"Произошла ошибка: {context.error}")
    if update.effective_message:
        await update.effective_message.reply_text("❌ Произошла ошибка. Пожалуйста, попробуйте позже.")

def main():
    # Инициализируем базу данных
    init_db()
    
    # Создаем приложение
    app = Application.builder().token(TELEGRAM_TOKEN).build()
    
    # Добавляем обработчики команд
    app.add_handler(CommandHandler("start", start_command))
    app.add_handler(CommandHandler("clear", clear_command))
    app.add_handler(CommandHandler("help", help_command))
    
    # Добавляем обработчики сообщений
    app.add_handler(CallbackQueryHandler(button_handler))
    app.add_handler(MessageHandler(filters.Document.ALL, handle_document))
    app.add_handler(MessageHandler(filters.VOICE, handle_voice))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    
    # Обработчик ошибок
    app.add_error_handler(error_handler)
    
    # Запускаем бота
    logger.info("🚀 Бот запущен и готов к работе!")
    app.run_polling()

if __name__ == "__main__":
    main()
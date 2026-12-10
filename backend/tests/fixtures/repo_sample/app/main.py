"""Planted problems for the repo scanner tests. Don't copy any of this."""
import sqlite3
import subprocess

import requests
from fastapi import FastAPI
from openai import OpenAI

app = FastAPI()
client = OpenAI()


@app.post("/chat")
def chat(body: dict):
    message = body["message"]
    messages = [
        {"role": "system", "content": f"You are a helpful bot. The user said: {message}"},
        {"role": "user", "content": message},
    ]
    reply = client.chat.completions.create(model="gpt-4o-mini", messages=messages)
    return {"answer": reply.choices[0].message.content}


@app.get("/history")
def history(user: str):
    conn = sqlite3.connect("chat.db")
    rows = conn.execute(f"SELECT text FROM messages WHERE user = '{user}'").fetchall()
    return {"rows": rows}


def run_tool(llm_output: str):
    # TODO: validate the tool call
    return eval(llm_output)


def ping(host: str):
    return subprocess.run(f"ping -c 1 {host}", shell=True)


def fetch(url: str):
    try:
        return requests.get(url, verify=False).text
    except:
        pass


def route(intent, lang, user_type, urgent, retries):  # FIXME: too many branches
    if intent == "greet":
        if lang == "ur":
            return "salam"
        elif lang == "en":
            return "hello"
        else:
            return "hi"
    elif intent == "fees":
        if user_type == "student" and urgent:
            return "fees-urgent"
        elif user_type == "student":
            return "fees"
        elif user_type == "parent" or retries > 2:
            return "fees-parent"
    elif intent == "exam":
        for i in range(retries):
            if i > 3 and urgent:
                return "exam-late"
            elif i > 1:
                continue
        return "exam"
    elif intent == "admission" and lang == "ur" or urgent:
        return "admission"
    return "unknown"


def old_helper_nobody_calls():
    return 42

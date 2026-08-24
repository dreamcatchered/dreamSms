#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Скрипт для регистрации клиента sms_admin в DreamID
Запустите на сервере: python3 register_dreamid_client.py
"""

import sqlite3
import json
import os

def register_client():
    """Регистрация клиента sms_admin в DreamID"""
    
    # Путь к базе данных auth проекта
    db_path = '/home/dream/projects/auth/dreamid.db'
    
    if not os.path.exists(db_path):
        print(f"❌ База данных не найдена: {db_path}")
        print("💡 Убедитесь, что auth проект установлен и БД создана")
        return
    
    client_id = 'sms_admin'
    client_secret = '[REDACTED]'
    client_name = 'dreamSMS Admin Panel'
    redirect_uri = 'https://sms.dreampartners.online/admin/auth/callback'
    
    try:
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        c = conn.cursor()
        
        # Проверяем существует ли клиент
        c.execute("SELECT * FROM clients WHERE client_id = ?", (client_id,))
        existing = c.fetchone()
        
        if existing:
            print(f"✅ Клиент '{client_id}' уже существует!")
            print(f"   Client ID: {existing['client_id']}")
            print(f"   Client Secret: {existing['client_secret']}")
            
            # Парсим redirect_uris
            try:
                current_uris = json.loads(existing['allowed_redirect_uris'])
            except:
                current_uris = []
            
            print(f"   Redirect URIs: {current_uris}")
            
            # Проверяем нужно ли обновить
            if existing['client_secret'] != client_secret or redirect_uri not in current_uris:
                print("\n⚠️  Обновляю данные клиента...")
                
                # Добавляем redirect_uri если его нет
                if redirect_uri not in current_uris:
                    current_uris.append(redirect_uri)
                
                c.execute("""
                    UPDATE clients 
                    SET client_secret = ?, 
                        name = ?, 
                        allowed_redirect_uris = ?
                    WHERE client_id = ?
                """, (client_secret, client_name, json.dumps(current_uris), client_id))
                
                conn.commit()
                print("✅ Клиент обновлен!")
        else:
            print(f"📝 Создаю нового клиента '{client_id}'...")
            
            # Создаем нового клиента
            redirect_uris_json = json.dumps([redirect_uri])
            
            c.execute("""
                INSERT INTO clients (client_id, client_secret, name, allowed_redirect_uris)
                VALUES (?, ?, ?, ?)
            """, (client_id, client_secret, client_name, redirect_uris_json))
            
            conn.commit()
            print("✅ Клиент успешно создан!")
        
        conn.close()
        
        print("\n📋 Данные клиента:")
        print(f"   Client ID: {client_id}")
        print(f"   Client Secret: {client_secret}")
        print(f"   Redirect URI: {redirect_uri}")
        print("\n🎉 Готово! Теперь можно входить через https://sms.dreampartners.online/admin")
        
    except sqlite3.Error as e:
        print(f"❌ Ошибка SQLite: {e}")
    except Exception as e:
        print(f"❌ Ошибка: {e}")
        import traceback
        traceback.print_exc()

if __name__ == '__main__':
    register_client()

"""Weather chatbot. The model reads the question and words the answer; code
supplies every fact.

    message -> understand.py (model, or plain rules) -> places.py (geocode)
            -> weather_app.get_weather -> facts.py (pick the facts)
            -> chat.py (model words them; numbers.py checks them) -> reply
"""

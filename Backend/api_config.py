import os, time
from dotenv import load_dotenv
from groq import Groq

load_dotenv()

keys_str = os.getenv("GROQ_API_KEYS")
API_KEYS = [k.strip() for k in keys_str.split(',') if k.strip()] if keys_str else []

if not API_KEYS:
    raise ValueError("No Groq API keys found in .env")

class MultiKeyGroqAdapter:
    def __init__(self, api_keys, model_name):
        self.clients = [Groq(api_key=key) for key in api_keys]
        self.model_name = model_name
        self.current_key_index = 0

    def _get_next_client(self):
        client = self.clients[self.current_key_index]
        self.current_key_index = (self.current_key_index + 1) % len(self.clients)
        return client

    def generate_content(self, prompt, system_message="You are a helpful assistant."):
        """
        Groq uses 'messages' format. 
        We map your existing 'prompt' calls to this format.
        """
        max_attempts = len(self.clients) * 2
        for attempt in range(max_attempts):
            client = self._get_next_client()
            try:
                completion = client.chat.completions.create(
                    model=self.model_name,
                    messages=[
                        {"role": "system", "content": system_message},
                        {"role": "user", "content": prompt}
                    ],
                    temperature=0.2, # Lower for structured JSON output
                    max_tokens=4096
                )
                # Mimic Gemini's response structure to minimize route changes
                class ResponseProxy:
                    def __init__(self, text): self.text = text
                
                return ResponseProxy(completion.choices[0].message.content)

            except Exception as e:
                print(f"❌ Groq error on key {self.current_key_index}: {e}")
                if "rate_limit_exceeded" in str(e).lower():
                    time.sleep(2)
                    continue
                if attempt == max_attempts - 1:
                    raise e
        return None

# Initialize with a high-performance Llama model
try:
    groq_model = MultiKeyGroqAdapter(API_KEYS, os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile"))
    print(f"✅ Groq Model initialized successfully")
except Exception as e:
    print(f"❌ Error initializing Groq Model: {e}")
    groq_model = None
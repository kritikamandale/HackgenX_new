"""
ML Microservice for AI Complaint Department Classification & Sentiment Analysis
Based on: Copy of new_BERT_classification.ipynb

Loads:
  1. DistilBERT fine-tuned department classifier (from ./dept_model/)
  2. j-hartmann/emotion-english-distilroberta-base (HuggingFace sentiment)

Falls back to keyword-based classification if models are unavailable.

Run: uvicorn app:app --reload --port 8000
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import os
import torch

# ─── App Setup ─────────────────────────────────────────────────────────────────
app = FastAPI(title="AI Complaint Classifier", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# ─── Model Loading ─────────────────────────────────────────────────────────────
dept_model = None
dept_tokenizer = None
emotion_pipeline = None
DEPT_MODEL_PATH = "./dept_model"

EMOTION_MAP = {
    "anger":    "Angry",
    "fear":     "Concerned",
    "sadness":  "Frustrated",
    "joy":      "Appreciative",
    "neutral":  "Neutral",
    "disgust":  "Furious",
    "surprise": "Concerned",
}

print("[ML Service] Loading models...")

# Try to load fine-tuned DistilBERT department model
if os.path.exists(DEPT_MODEL_PATH):
    try:
        from transformers import DistilBertTokenizerFast, DistilBertForSequenceClassification
        dept_tokenizer = DistilBertTokenizerFast.from_pretrained(DEPT_MODEL_PATH)
        dept_model = DistilBertForSequenceClassification.from_pretrained(DEPT_MODEL_PATH)
        dept_model.eval()
        print(f"[ML Service] ✅ Department model loaded from '{DEPT_MODEL_PATH}'")
    except Exception as e:
        print(f"[ML Service] ⚠️  Could not load dept model: {e} — using keyword fallback")
else:
    print(f"[ML Service] ⚠️  '{DEPT_MODEL_PATH}' not found — using keyword fallback for departments")

# Try to load emotion/sentiment pipeline from HuggingFace
try:
    from transformers import pipeline
    emotion_pipeline = pipeline(
        "text-classification",
        model="j-hartmann/emotion-english-distilroberta-base",
        return_all_scores=False,
    )
    print("[ML Service] ✅ Emotion/sentiment model loaded (j-hartmann/emotion-english-distilroberta-base)")
except Exception as e:
    print(f"[ML Service] ⚠️  Could not load emotion model: {e} — using rule-based sentiment")


# ─── Keyword Fallback ───────────────────────────────────────────────────────────
# Compound keywords (multi-word) are listed separately — they get 3x weight
# so a single compound match beats many single-word matches from wrong depts.
COMPOUND_KEYWORDS = {
    "Electricity":  ["street light", "street lights", "street lamp", "street lamps",
                     "lamp post", "lamp posts", "light not working", "lights not working",
                     "no light", "no lights", "no electricity", "power cut", "power outage",
                     "power failure", "short circuit", "live wire", "electric shock"],
    "Water Supply": ["no water", "water supply", "water pipe", "sewage overflow",
                     "water leak", "pipe burst", "water logging"],
    "Roads":        ["road repair", "road damage", "traffic jam", "speed breaker"],
    "Sanitation":   ["garbage collection", "waste disposal", "open defecation",
                     "public toilet", "garbage dump"],
    "Public Works": ["municipal work", "public park", "tree fall", "fallen tree"],
    "Billing":      ["wrong bill", "excess charge", "billing error", "payment failed"],
    "Tech Support": ["tech support", "login issue", "website down", "app not working"],
}

SINGLE_KEYWORDS = {
    "Electricity":  ["electricity", "power", "wire", "electric", "voltage", "blackout",
                     "outage", "transformer", "shock", "current", "streetlight", "streetlights"],
    "Water Supply": ["water", "pipe", "leak", "drain", "sewage", "tap", "flood", "overflow",
                     "pump", "boring", "tanker", "supply"],
    "Roads":        ["road", "pothole", "footpath", "bridge", "traffic", "signal",
                     "construction", "pavement", "divider", "flyover"],
    "Sanitation":   ["garbage", "waste", "sanitation", "toilet", "smell", "trash",
                     "litter", "cleaning", "dustbin", "compost", "sweeping"],
    "Public Works": ["park", "tree", "building", "public", "municipal", "garden",
                     "infrastructure", "maintenance"],
    "Billing":      ["bill", "charge", "refund", "payment", "overcharge", "invoice",
                     "tax", "receipt", "penalty", "fine"],
    "Tech Support": ["app", "website", "portal", "login", "technical", "system",
                     "error", "software", "digital", "online"],
}

URGENCY_WORDS = {
    "high":       ["urgent", "dangerous", "critical", "immediately", "asap", "emergency",
                   "life-threatening", "fire", "accident", "burst", "collapse"],
    "frustrated": ["frustrated", "angry", "unacceptable", "terrible", "worst", "horrible",
                   "disgusting", "pathetic", "fed up"],
    "neutral":    ["please", "kindly", "request", "inform", "suggest"],
}


def keyword_classify_department(text: str) -> tuple[str, float]:
    lower = text.lower()
    scores: dict[str, float] = {}

    # Compound/phrase keywords get weight 3 (more specific, higher priority)
    for dept, phrases in COMPOUND_KEYWORDS.items():
        hit = sum(3 for phrase in phrases if phrase in lower)
        if hit:
            scores[dept] = scores.get(dept, 0) + hit

    # Single keywords get weight 1
    for dept, words in SINGLE_KEYWORDS.items():
        hit = sum(1 for w in words if w in lower)
        if hit:
            scores[dept] = scores.get(dept, 0) + hit

    if scores:
        best = max(scores, key=scores.get)
        confidence = min(0.95, 0.50 + scores[best] * 0.05)
        return best, round(confidence, 2)
    return "Public Works", 0.40


def rule_based_sentiment(text: str) -> str:
    lower = text.lower()
    if any(w in lower for w in URGENCY_WORDS["high"]):
        return "Urgent"
    if any(w in lower for w in URGENCY_WORDS["frustrated"]):
        return "Frustrated"
    if any(w in lower for w in URGENCY_WORDS["neutral"]):
        return "Neutral"
    return "Concerned"


# ─── Core Prediction Functions ─────────────────────────────────────────────────
def predict_department(text: str) -> tuple[str, float]:
    """Returns (department_label, confidence)"""
    if dept_model is not None and dept_tokenizer is not None:
        try:
            inputs = dept_tokenizer(
                text,
                return_tensors="pt",
                truncation=True,
                padding=True,
                max_length=128,
            )
            with torch.no_grad():
                outputs = dept_model(**inputs)
                probs = torch.softmax(outputs.logits, dim=1)
                predicted_id = torch.argmax(probs, dim=1).item()
                confidence = probs[0][predicted_id].item()
            label = dept_model.config.id2label[predicted_id]
            return label, round(confidence, 3)
        except Exception as e:
            print(f"[predict_department] error: {e}")

    return keyword_classify_department(text)


def predict_sentiment(text: str) -> tuple[str, float]:
    """Returns (sentiment_label, confidence)"""
    if emotion_pipeline is not None:
        try:
            result = emotion_pipeline(text[:512])[0]
            raw_label = result["label"].lower()
            score = round(result["score"], 3)
            mapped = EMOTION_MAP.get(raw_label, "Neutral")
            return mapped, score
        except Exception as e:
            print(f"[predict_sentiment] error: {e}")

    label = rule_based_sentiment(text)
    return label, 0.75


# ─── API Models ────────────────────────────────────────────────────────────────
class PredictRequest(BaseModel):
    text: str


class PredictResponse(BaseModel):
    department: str
    department_confidence: float
    sentiment: str
    sentiment_confidence: float
    model_used: str


# ─── Endpoints ────────────────────────────────────────────────────────────────
@app.get("/")
def health():
    return {
        "status": "running",
        "dept_model_loaded": dept_model is not None,
        "emotion_model_loaded": emotion_pipeline is not None,
    }


@app.post("/predict", response_model=PredictResponse)
def predict(req: PredictRequest):
    text = req.text.strip()
    if not text:
        return PredictResponse(
            department="Unknown",
            department_confidence=0.0,
            sentiment="Neutral",
            sentiment_confidence=0.0,
            model_used="none",
        )

    dept, dept_conf = predict_department(text)
    sent, sent_conf = predict_sentiment(text)

    model_flags = []
    if dept_model is not None:
        model_flags.append("distilbert-dept")
    else:
        model_flags.append("keyword-dept")
    if emotion_pipeline is not None:
        model_flags.append("distilroberta-emotion")
    else:
        model_flags.append("rule-emotion")

    return PredictResponse(
        department=dept,
        department_confidence=dept_conf,
        sentiment=sent,
        sentiment_confidence=sent_conf,
        model_used="+".join(model_flags),
    )

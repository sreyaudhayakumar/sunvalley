# # crop_clinic/gemini_service.py
import base64
import mimetypes
import requests
from django.conf import settings
from django.contrib.gis.geos import Point
from django.contrib.gis.measure import D
from django.utils import timezone
from datetime import timedelta
from crop_clinic.models import IssuePattern
from accounts.models import CustomUser
from notifications.models import Notification
from notifications.services import send_notification_push
from django.db.models import Q
from django.utils.translation import gettext as _
from accounts.services.i18n import for_user
import json
from crop_clinic.models import (
    AdminIssueNotification,
    AreaAlert,
    AreaAlertRecipient,
    ExpertQuery,
    IssuePattern,
)
from accounts.models import CustomUser
from django.contrib.gis.measure import D
from farmzone.models import Farm
from django.contrib.gis.geos import Point
from django.utils import timezone
from crop_clinic.services.speech_service import speech_to_text
import re
import logging
import google.generativeai as genai
from PIL import Image
from io import BytesIO
genai.configure(api_key=settings.GEMINI_API_KEY)

logger = logging.getLogger(__name__)

# GEMINI_URL = (
#     "https://generativelanguage.googleapis.com/v1/"
#     "models/gemini-3-flash-preview:generateContent"
# )


LANG_MAP = {
    # English
    "en": "English",
    "english": "English",

    # Malayalam
    "ml": "Malayalam",
    "malayalam": "Malayalam",

    # Tamil
    "ta": "Tamil",
    "tamil": "Tamil",

    # Hindi
    "hi": "Hindi",
    "hindi": "Hindi",

    # Telugu
    "te": "Telugu",
    "telugu": "Telugu",

    # Kannada
    "kn": "Kannada",
    "kannada": "Kannada",

    # Bengali
    "bn": "Bengali",
    "bengali": "Bengali",

    # Marathi
    "mr": "Marathi",
    "marathi": "Marathi",

    # Gujarati
    "gu": "Gujarati",
    "gujarati": "Gujarati",

    # Punjabi
    "pa": "Punjabi",
    "punjabi": "Punjabi",

    # Odia
    "or": "Odia",
    "odia": "Odia",

    # Assamese
    "as": "Assamese",
    "assamese": "Assamese",

    # Urdu
    "ur": "Urdu",
    "urdu": "Urdu",

    # Sanskrit (optional)
    "sa": "Sanskrit",
    "sanskrit": "Sanskrit",
}

def image_url_to_base64(url):
    try:
        response = requests.get(url)
        if response.status_code == 200:
            return base64.b64encode(response.content).decode("utf-8")
    except Exception as e:
        logger.error(f"Image fetch failed: {e}")
    return None

def normalize(text):
    if not text:
        return "unknown"
    return text.lower().strip().replace(" ", "_")

def ask_gemini(question, farm, zone, subzone, crop, image=None, language="en"):
    language = LANG_MAP.get(language.lower(), "English")
    logger.info("GEMINI KEY FROM SETTINGS: %s", settings.GEMINI_API_KEY)
    contents = [
        {
            # "role": "user",
            "parts": [
                {
                    "text": f"""
You are an agriculture expert.
Respond ONLY in {language} language.

Farm: {farm.name if farm else 'N/A'}
Zone: {zone.name if zone else 'N/A'}
Sub Zone: {subzone.name if subzone else 'N/A'}
Crop: {crop.crop_name if crop else 'N/A'}

Question:
{question}

Give clear, farmer-friendly advice.
"""
                }
            ]
        }
    ]

    #  SAFE IMAGE HANDLING
    if image:
        image.open("rb")  # ensure file is open
        image_bytes = image.read()
        image_base64 = base64.b64encode(image_bytes).decode("utf-8")

        #  Guess MIME type from file name
        mime_type, _encoding = mimetypes.guess_type(image.name)
        if not mime_type:
            mime_type = "image/jpeg"  # fallback

        contents[0]["parts"].append({
            "inline_data": {
                "mime_type": mime_type,
                "data": image_base64
            }
        })

    # 🔍 ADD DEBUG HERE ⬇️⬇️⬇️
    # print("🔍 DEBUG GEMINI_API_KEY:", settings.GEMINI_API_KEY)
    # print("🔍 DEBUG GEMINI FULL URL:", f"{GEMINI_URL}?key={settings.GEMINI_API_KEY}")

    model = genai.GenerativeModel("gemini-3-flash-preview")

    parts = []

    # text
    parts.append(contents[0]["parts"][0]["text"])

    # image (if exists)
    if image:
        try:
            from PIL import Image
            from io import BytesIO

            image.seek(0)
            img = Image.open(image).convert("RGB")
            parts.append(img)
        except Exception as e:
            logger.error("Image processing failed: %s", e)

    response = model.generate_content(parts)

    return {
        "candidates": [
            {
                "content": {
                    "parts": [
                        {"text": response.text}
                    ]
                }
            }
        ]
    }

# AI-Powered Issue Detection using Gemini API


def get_farm_centroid(farm):
    """Get the centroid (center point) of the farm's boundary"""
    if farm.boundary:
        centroid = farm.boundary.centroid
        return centroid.y, centroid.x  # latitude, longitude
    return None, None


def find_nearby_farms(center_point, radius_km=10):
    """Find farms within radius using GeoDjango spatial queries"""
    from farmzone.models import Farm
    
    if isinstance(center_point, Farm):
        if not center_point.boundary:
            return Farm.objects.none()
        center_point = center_point.boundary.centroid
    
    nearby_farms = Farm.objects.filter(
        boundary__distance_lte=(center_point, D(km=radius_km))
    ).exclude(boundary__isnull=True)
    
    return nearby_farms


def extract_query_content(query):
    """
    Extract all content from an ExpertQuery including text, voice, images
    
    Returns:
        dict with 'combined_text', 'images'
    """
    content = {
        "combined_text": "",
        "images": []
    }

    text_parts = []

    # ✅ TEXT
    if query.query_title:
        text_parts.append(query.query_title)

    if query.query_description:
        text_parts.append(query.query_description)

    # ✅ VOICE → TEXT
    if query.voice_note:
        try:
            voice_text = speech_to_text(query.voice_note)
            if voice_text:
                text_parts.append(voice_text)
        except Exception as e:
            logger.error("Voice transcription failed: %s", e)

    # ✅ IMPORTANT: HANDLE DB FILE FIELDS → CONVERT TO URL
    if query.image:
        try:
            content["images"].append(query.image.url)
        except Exception as e:
            logger.error("Image URL extraction failed: %s", e)

    # (optional video later)
    # if query.video:
    #     pass

    # ✅ IMPORTANT: HANDLE JSON MEDIA FILES (PRIMARY SOURCE)
    for media in query.media_files or []:
        if media.get("type") == "image" and media.get("url"):
            content["images"].append(media["url"])

    # ✅ REMOVE DUPLICATES (IMPORTANT)
    content["images"] = list(set(content["images"]))

    # ✅ COMBINE TEXT
    combined_text = " ".join(text_parts).strip()

    # 🔥 CRITICAL FALLBACK (prevents "unknown")
    if not combined_text:
        combined_text = "crop issue detected from image"

    content["combined_text"] = combined_text

    logger.info("Combined Text: %s", content["combined_text"])
    logger.info("Images: %s", content["images"])

    return content


def analyze_issue_with_ai(query_content, crop_name):

    prompt = f"""
You are an agricultural expert AI.

Analyze BOTH:
1. Farmer text description
2. Uploaded crop images

Even if text is vague like "what is this issue", use image to detect problem.

Return JSON:

{{
  "issue_category": "disease/pest/nutrient_deficiency/irrigation/unknown",
  "key_symptoms": ["symptom1", "symptom2"],
  "severity_indicators": ["mild/moderate/severe"],
  "confidence": 0.0-1.0,
  "summary": "clear explanation"
}}

Farmer text:
{query_content.get("combined_text", "No description")}

IMPORTANT:
- If image shows symptoms, DO NOT return empty keywords
- Always extract visible symptoms
"""

    # ✅ BUILD INPUT FOR SDK
    parts = []

    # TEXT FIRST
    parts.append(prompt)

    # IMAGES NEXT (PIL format)
    for image_url in query_content.get("images", []):
        try:
            response = requests.get(image_url, timeout=10)
            if response.status_code != 200:
                continue

            img = Image.open(BytesIO(response.content)).convert("RGB")
            parts.append(img)

        except Exception as e:
            logger.error("Failed to process image: %s", e)

    logger.info("INPUT TEXT: %s", query_content.get("combined_text"))
    logger.info("IMAGE COUNT: %s", len(query_content.get("images", [])))
    logger.info("TOTAL PARTS SENT: %s", len(parts))

    try:
        # ✅ USE GEMINI SDK
        try:
            model = genai.GenerativeModel("gemini-3-flash-preview")
            response = model.generate_content(parts)
        except Exception:
            model = genai.GenerativeModel("gemini-1.5-flash")
            response = model.generate_content(parts)

        ai_text = response.text

        logger.info("RAW AI TEXT: %s", ai_text)

        # ✅ JSON PARSER
        def extract_json(text):
            try:
                import re
                cleaned = text.replace("```json", "").replace("```", "").strip()
                match = re.search(r"\{.*\}", cleaned, re.DOTALL)
                if not match:
                    return None
                return json.loads(match.group())
            except Exception as e:
                logger.error("JSON extraction failed: %s", e)
                return None

        analysis = extract_json(ai_text)

        # ✅ SAFETY FIXES
        if analysis:
            if not analysis.get("key_symptoms"):
                text = query_content.get("combined_text", "")
                analysis["key_symptoms"] = text.lower().split()[:3]

            if not analysis.get("issue_category"):
                analysis["issue_category"] = "unknown"

        if not analysis:
            raise ValueError("Invalid AI JSON")

        return analysis

    except Exception as e:
        logger.error("AI analysis failed: %s", e)

        return {
            "issue_category": "unknown",
            "key_symptoms": query_content.get('combined_text', '').split()[:5],
            "severity_indicators": [],
            "confidence": 0.3,
            "summary": query_content.get('combined_text', '')[:100]
        }


def compare_issues_with_ai(new_query_analysis, existing_query, crop_name):
    """
    Use Gemini AI to determine if two issues are similar
    
    Args:
        new_query_analysis: dict from analyze_issue_with_ai for new query
        existing_query: ExpertQuery object
        crop_name: name of the crop
    
    Returns:
        dict with:
        - is_similar: bool
        - similarity_score: float (0-1)
        - reasoning: str
    """
    
    # Extract content from existing query
    # existing_content = extract_query_content(existing_query)
    # existing_analysis = analyze_issue_with_ai(existing_content, crop_name)
    existing_analysis = existing_query.ai_metadata or {}
    
    # Build comparison prompt
    prompt = f"""
You are an agricultural expert comparing two crop issue reports for {crop_name}.

Issue 1 (New Report):
- Category: {new_query_analysis.get('issue_category')}
- Symptoms: {', '.join(new_query_analysis.get('key_symptoms', []))}
- Summary: {new_query_analysis.get('summary')}

Issue 2 (Existing Report):
- Category: {existing_analysis.get('issue_category')}
- Symptoms: {', '.join(existing_analysis.get('key_symptoms', []))}
- Summary: {existing_analysis.get('summary')}

Determine if these are the SAME or SIMILAR agricultural issues that farmers are facing.
Consider:
- Same disease/pest/problem?
- Similar symptoms?
- Could be the same outbreak?

Respond ONLY with valid JSON:
{{
    "is_similar": true or false,
    "similarity_score": 0.0 to 1.0,
    "reasoning": "brief explanation"
}}
"""
    
    try:
        # response = requests.post(
        #     f"{GEMINI_URL}?key={settings.GEMINI_API_KEY}",
        #     json={"contents": [{"role": "user", "parts": [{"text": prompt}]}]},
        #     timeout=30
        # )
        # response.raise_for_status()
        # result = response.json()
        
        # ai_text = result["candidates"][0]["content"]["parts"][0]["text"]
        # ai_text = ai_text.replace('```json', '').replace('```', '').strip()
        # comparison = json.loads(ai_text)
        
        # return comparison
        model = genai.GenerativeModel("gemini-3-flash-preview")

        response = model.generate_content(prompt)

        ai_text = response.text

        ai_text = ai_text.replace('```json', '').replace('```', '').strip()

        comparison = json.loads(ai_text)

        return comparison
                
    except Exception as e:
        logger.error("AI comparison failed: %s", e)
        # Fallback to simple keyword matching
        new_keywords = set(new_query_analysis.get('key_symptoms', []))
        existing_keywords = set(existing_analysis.get('key_symptoms', []))
        
        if new_keywords and existing_keywords:
            intersection = new_keywords.intersection(existing_keywords)
            union = new_keywords.union(existing_keywords)
            similarity = len(intersection) / len(union) if union else 0
            
            return {
                "is_similar": similarity > 0.5,
                "similarity_score": similarity,
                "reasoning": "Keyword-based fallback comparison"
            }
        
        return {
            "is_similar": False,
            "similarity_score": 0.0,
            "reasoning": "Comparison failed"
        }


def detect_similar_issues_ai(new_query, radius_km=10, min_reports=3):

    logger.info("FAST Pattern Detection for query: %s", new_query.id)

    # Crop-only query (no farm) has no location, so it cannot be part of an area pattern.
    if not new_query.farm_id:
        logger.info("Skipping pattern detection: query has no farm")
        return None

    #  Get centroid
    lat, lng = get_farm_centroid(new_query.farm)
    if not lat or not lng:
        return None

    center_point = Point(lng, lat)

    #  Nearby farms
    nearby_farms = find_nearby_farms(center_point, radius_km=radius_km)

    #  Get nearby queries (NO AI CALLS, past 14 days only)
    recent_date_limit = timezone.now() - timedelta(days=14)
    nearby_queries = ExpertQuery.objects.filter(
        farm__in=nearby_farms,
        crop=new_query.crop,
        created_at__gte=recent_date_limit,
        ai_metadata__isnull=False
    ).exclude(id=new_query.id)

    if not nearby_queries.exists():
        return None

    new_meta = new_query.ai_metadata or {}
    if not new_meta:
        logger.info("Skipping pattern detection: AI metadata missing")
        return None
    # def flatten_keywords(keywords):
    #     words = []
    #     for phrase in keywords:
    #         words.extend(phrase.lower().replace("-", " ").split())
    #     return set(words)

    # new_keywords = flatten_keywords(new_meta.get("key_symptoms", []))
    # existing_keywords = flatten_keywords(meta.get("key_symptoms", []))
    # if not new_keywords:
    #     logger.info("Skipping: No keywords extracted")
    #     return None
    new_category = new_meta.get("issue_category")

    # similar_queries = []

    # for q in nearby_queries:
    #     meta = q.ai_metadata or {}

    #     existing_keywords = set(meta.get("key_symptoms", []))
    #     existing_category = meta.get("issue_category")

    #     #  keyword similarity
    #     intersection = new_keywords.intersection(existing_keywords)
    #     union = new_keywords.union(existing_keywords)

    #     score = len(intersection) / len(union) if union else 0

    #     #  category boost (do not boost if category is 'unknown')
    #     if new_category != "unknown" and new_category == existing_category:
    #         score += 0.6

    #     logger.debug("Score with %s: %s (Category: %s)", q.id, score, existing_category)

    #     if score >= 0.15:
    #         similar_queries.append(q)

    similar_queries = []

    # Step 1: fast filter (cheap)
    pre_filtered = []
    for q in nearby_queries:
        meta = q.ai_metadata or {}
        if meta.get("issue_category") == new_category:
            pre_filtered.append(q)

    logger.info(f"Pre-filtered queries: {len(pre_filtered)}")

    # Step 2: AI semantic comparison (accurate)
    for q in pre_filtered[:5]:  # limit to 5 for performance
        try:
            comparison = compare_issues_with_ai(
                new_query_analysis=new_meta,
                existing_query=q,
                crop_name=new_query.crop.crop_name
            )

            score = comparison.get("similarity_score", 0)
            is_similar = comparison.get("is_similar", False)

            logger.info(f"""
                AI Comparison:
                Query: {q.id}
                Score: {score}
                Similar: {is_similar}
                Reason: {comparison.get('reasoning')}
                """)

            if is_similar or score >= 0.6:
                similar_queries.append(q)

        except Exception as e:
            logger.error(f"AI comparison failed for {q.id}: {e}")

    #  Check minimum farmers
    if len(similar_queries) + 1 < min_reports:
        logger.info("Not enough similar queries")
        return None

    all_queries = [new_query] + similar_queries

    #  Calculate center
    latitudes, longitudes = [], []

    for q in all_queries:
        lat, lng = get_farm_centroid(q.farm)
        if lat and lng:
            latitudes.append(lat)
            longitudes.append(lng)

    center_lat = sum(latitudes) / len(latitudes)
    center_lng = sum(longitudes) / len(longitudes)

    affected_count = len(all_queries)

    #  Severity
    if affected_count >= 10:
        severity = "critical"
    elif affected_count >= 5:
        severity = "high"
    elif affected_count >= 3:
        severity = "medium"
    else:
        severity = "low"

    #  Create / update pattern
    issue_pattern, created = IssuePattern.objects.get_or_create(
        crop=new_query.crop,
        is_active=True,
        center_latitude__range=(center_lat - 0.1, center_lat + 0.1),
        center_longitude__range=(center_lng - 0.1, center_lng + 0.1),
        defaults={
            "issue_summary": f"{new_category} detected",
            "center_latitude": center_lat,
            "center_longitude": center_lng,
            "affected_farms_count": affected_count,
            "first_reported_at": timezone.now(),
            "last_reported_at": timezone.now(),
            "severity": severity,
            "ai_metadata": new_meta,
        }
    )

    if not created:
        issue_pattern.affected_farms_count = affected_count
        issue_pattern.last_reported_at = timezone.now()
        issue_pattern.severity = severity
        issue_pattern.save()

    issue_pattern.related_queries.add(*all_queries)

    logger.info("Pattern created: %s", issue_pattern.id)

    return issue_pattern


def _pattern_alert_texts(issue_pattern):
    """(title, message, push summary) of the admin pattern alert, in the active language."""
    ai_meta = issue_pattern.ai_metadata or {}
    values = {
        "severity": issue_pattern.severity.upper(),
        "category": ai_meta.get("issue_category", _("Issue")),
        "issue": issue_pattern.issue_summary,
        "crop": issue_pattern.crop.crop_name,
        "farms": issue_pattern.affected_farms_count,
        "location": f"{issue_pattern.center_latitude:.4f}, {issue_pattern.center_longitude:.4f}",
        "severity_label": issue_pattern.get_severity_display(),
        "confidence": f"{ai_meta.get('avg_confidence', 0):.1%}",
        "symptoms": ", ".join(ai_meta.get("key_symptoms", [])[:3]),
        "first_reported": issue_pattern.first_reported_at.strftime("%Y-%m-%d"),
    }
    title = _("%(severity)s: %(category)s Detected") % values
    message = "\n".join([
        _("AI-Detected Pattern Alert"),
        "",
        _("Issue: %(issue)s") % values,
        _("Crop: %(crop)s") % values,
        _("Affected farms: %(farms)s") % values,
        _("Location: %(location)s") % values,
        _("Severity: %(severity_label)s") % values,
        _("AI Confidence: %(confidence)s") % values,
        _("Key Symptoms: %(symptoms)s") % values,
        _("First reported: %(first_reported)s") % values,
    ])
    push_summary = _("%(severity)s Alert: %(issue)s detected in %(crop)s across %(farms)s farms.") % values
    return title, message, push_summary


def _area_alert_texts(issue_pattern, custom_message=None):
    """(title, message, push summary) of the farmers' area alert, in the active language.
    A message the admin typed (custom_message) is sent as written."""
    ai_meta = issue_pattern.ai_metadata or {}
    crop = issue_pattern.crop.crop_name
    values = {
        "crop": crop,
        "issue": issue_pattern.issue_summary,
        "farms": issue_pattern.affected_farms_count,
        "severity": issue_pattern.get_severity_display(),
    }
    title = _("Area Alert: %(category)s") % {
        "category": ai_meta.get("issue_category", _("%(crop)s Issue") % {"crop": crop})
    }
    if custom_message:
        message = custom_message
    else:
        message = (
            " " + _("Important Alert for %(crop)s farmers!") % values + "\n\n"
            + _("Issue Detected: %(issue)s") % values + "\n"
            + _("Affected farms: %(farms)s") % values + "\n"
            + _("Severity: %(severity)s") % values + "\n"
            + _("Key Symptoms to Watch:") + "\n"
            + "\n".join(f"• {symptom}" for symptom in ai_meta.get("key_symptoms", [])[:5])
            + "\n\n" + _("Please inspect your %(crop)s crops immediately.") % values + "\n"
            + _("Contact our experts if you notice similar symptoms.")
        )
    push_summary = _("Area alert for %(crop)s: %(issue)s. Affected farms: %(farms)s. Severity: %(severity)s.") % values
    return title, message, push_summary


def notify_admins_about_pattern(issue_pattern):
    """Send notifications to all crop clinic admins about detected pattern"""
    if issue_pattern.admin_notified:
        logger.info("Admins already notified")
        return
    
    admins = CustomUser.objects.filter(
        Q(is_staff=True) | Q(is_superuser=True)
    ).distinct()
    if not admins.exists():
        logger.info("No admins found")
        return
    
    for admin in admins:
        # Text in each admin's own language.
        with for_user(admin):
            notification_title, notification_message, push_summary = _pattern_alert_texts(issue_pattern)
        notification = Notification.objects.create(
            user=admin,
            crop=issue_pattern.crop,
            title=notification_title,
            message=notification_message,
            date=timezone.now().date(),
            is_read=False,
            payload_type="alert",
            route="/admin/crop-clinic/issue-patterns",
            push_summary=push_summary,
            priority="high",
        )
        
        AdminIssueNotification.objects.create(
            issue_pattern=issue_pattern,
            admin=admin
        )
        
        try:
            send_notification_push(notification)
            logger.info("AI-enhanced notification sent to admin: %s", admin.name)
        except Exception as e:
            logger.error("Failed to send push to %s: %s", admin.name, e)
    
    issue_pattern.admin_notified = True
    issue_pattern.admin_notified_at = timezone.now()
    issue_pattern.save(update_fields=['admin_notified', 'admin_notified_at'])
    
    logger.info("%d admins notified with AI insights", admins.count())


def check_and_notify_issue_pattern(expert_query):
    """
    Main function - AI-powered pattern detection
    Call this after creating an ExpertQuery
    """
    logger.info("AI-Powered Issue Detection Started")
    
    try:
        issue_pattern = detect_similar_issues_ai(expert_query)
        
        if issue_pattern:
            logger.info("Pattern detected by AI: %s", issue_pattern.id)
            notify_admins_about_pattern(issue_pattern)
            return issue_pattern
        else:
            logger.info("No pattern detected")
    except Exception as e:
        logger.error("Error in AI pattern detection: %s", e)
        import traceback
        traceback.print_exc()
    
    return None

import threading
from django.db import transaction

def process_query_async(query_id):
    """Background task to extract AI metadata and run pattern detection."""
    logger.info("[Async] Starting async analysis for query %s", query_id)
    try:
        from crop_clinic.models import ExpertQuery
        expert_query = ExpertQuery.objects.get(id=query_id)
        logger.debug("[Async] Query fetched: %s", expert_query)
        content = extract_query_content(expert_query)
        analysis = analyze_issue_with_ai(content, expert_query.crop.crop_name)

        analysis["issue_category"] = normalize(analysis.get("issue_category", "unknown"))

        expert_query.ai_metadata = analysis
        expert_query.save(update_fields=["ai_metadata"])

        logger.info("[Async] Stored AI metadata for query %s: %s", query_id, analysis)

        issue_pattern = detect_similar_issues_ai(expert_query)
        if issue_pattern:
            logger.info("[Async] Pattern detected: %s", issue_pattern.id)
            notify_admins_about_pattern(issue_pattern)

    except Exception as e:
        logger.error("[Async] Async processing failed for query %s: %s", query_id, e)

def trigger_async_analysis(expert_query_id):
    """Spawns a thread to process Gemini AI request and pattern matching in the background."""
    def on_commit():
        thread = threading.Thread(target=process_query_async, args=(expert_query_id,))
        # thread.daemon = True
        thread.start()
    
    transaction.on_commit(on_commit)



def send_area_wide_alert(issue_pattern, admin_user, custom_message=None):
    """Send area-wide alert to all farmers in the affected area"""
    from crop_clinic.models import AreaAlert, AreaAlertRecipient
    
    logger.info("Sending AI-analyzed area-wide alert for pattern: %s", issue_pattern.id)
    
    center_point = Point(issue_pattern.center_longitude, issue_pattern.center_latitude)
    nearby_farms = find_nearby_farms(center_point, radius_km=issue_pattern.radius_km)
    
    if not nearby_farms.exists():
        logger.info("No nearby farms found")
        return None
    
    farmers = CustomUser.objects.filter(farms__in=nearby_farms).distinct()
    
    logger.info("Found %d farmers to notify", farmers.count())
    
    # The alert record keeps the sending admin's language; each farmer gets their own below.
    with for_user(admin_user):
        alert_title, alert_message, _summary = _area_alert_texts(issue_pattern, custom_message)

    area_alert = AreaAlert.objects.create(
        issue_pattern=issue_pattern,
        title=alert_title,
        message=alert_message,
        sent_by=admin_user,
        total_recipients=farmers.count()
    )
    
    sent_count = 0
    for farmer in farmers:
        recipient = AreaAlertRecipient.objects.create(
            alert=area_alert,
            user=farmer
        )
        
        with for_user(farmer):
            farmer_title, farmer_message, push_summary = _area_alert_texts(issue_pattern, custom_message)
        notification = Notification.objects.create(
            user=farmer,
            crop=issue_pattern.crop,
            title=farmer_title,
            message=farmer_message,
            date=timezone.now().date(),
            is_read=False,
            payload_type="alert",
            route="/crop-alert-detail",
            push_summary=push_summary,
            priority="high",
        )
        
        try:
            send_notification_push(notification)
            recipient.notification_sent = True
            recipient.notification_sent_at = timezone.now()
            recipient.save(update_fields=['notification_sent', 'notification_sent_at'])
            sent_count += 1
        except Exception as e:
            logger.error("Failed to send to %s: %s", farmer.name, e)
    
    issue_pattern.area_alert_sent = True
    issue_pattern.area_alert_sent_at = timezone.now()
    issue_pattern.area_alert_sent_by = admin_user
    issue_pattern.save(update_fields=['area_alert_sent', 'area_alert_sent_at', 'area_alert_sent_by'])
    
    logger.info("AI-enhanced alert sent to %d/%d farmers", sent_count, farmers.count())
    
    return area_alert


def extract_ai_query_content(ai_query):
    content = {
        "text": "",
        "images": [],
        "voice_text": ""
    }

    if ai_query.question:
        content["text"] += ai_query.question

    if ai_query.ai_response:
        content["text"] += " " + ai_query.ai_response

    if ai_query.voice:
        try:
            content["voice_text"] = speech_to_text(ai_query.voice)
            content["text"] += " " + content["voice_text"]
        except Exception:
            pass

    if ai_query.image:
        content["images"].append(ai_query.image)

    content["combined_text"] = content["text"]
    return content


def generate_ai_alert_message(issue_pattern):
    """
    Always returns a dict with title & message
    """

    # Fallback for manual / missing AI metadata
    if not issue_pattern.ai_metadata:
        return {
            "title": "Crop Issue Alert",
            "message": (
                f"A potential issue has been detected in "
                f"{issue_pattern.crop.crop_name} farms in your area. "
                f"Please monitor your crops closely."
            )
        }

    category = issue_pattern.ai_metadata.get("issue_category", "Crop Issue")
    symptoms = issue_pattern.ai_metadata.get("key_symptoms", [])

    message = f"Issue detected: {category}."
    if symptoms:
        message += f" Symptoms observed: {', '.join(symptoms)}."

    return {
        "title": f"{category} Alert",
        "message": message
    }


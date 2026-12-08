# crop_clinic/speech_service.py
# IMPROVED VERSION with proper error handling and file management

import logging
import whisper
import os
import tempfile

# Load model once (important for performance)
# You can change "base" to "small", "medium", or "large" for better accuracy
model = whisper.load_model("base")


def speech_to_text(audio_file):
    """
    Convert audio file to text using Whisper
    
    Args:
        audio_file: Django FileField or UploadedFile object
    
    Returns:
        str: Transcribed text
    
    Raises:
        Exception: If transcription fails
    """
    temp_path = None
    
    try:
        # If the file is in memory (UploadedFile), save it temporarily
        if hasattr(audio_file, 'temporary_file_path'):
            # File is already on disk
            file_path = audio_file.temporary_file_path()
        elif hasattr(audio_file, 'path') and os.path.exists(audio_file.path):
            # File is a FileField with path
            file_path = audio_file.path
        else:
            # File is in memory, save temporarily
            audio_file.seek(0)  # Reset file pointer
            
            # Get file extension
            file_name = getattr(audio_file, 'name', 'audio.wav')
            file_ext = os.path.splitext(file_name)[1] or '.wav'
            
            # Create temporary file
            with tempfile.NamedTemporaryFile(delete=False, suffix=file_ext) as tmp_file:
                for chunk in audio_file.chunks():
                    tmp_file.write(chunk)
                temp_path = tmp_file.name
            
            file_path = temp_path
        
        # Transcribe the audio
        result = model.transcribe(file_path, language=None)  # Auto-detect language
        
        return result["text"]
    
    except Exception as e:
        logger.warning("Error in speech_to_text: %s", e)
        raise Exception(f"Failed to transcribe audio: {str(e)}")
    
    finally:
        # Clean up temporary file if created
        if temp_path and os.path.exists(temp_path):
            try:
                os.unlink(temp_path)
            except:
                pass


def speech_to_text_with_language(audio_file, language_code=None):
    """
    Convert audio file to text with specific language hint
    
    Args:
        audio_file: Django FileField or UploadedFile object
        language_code: Optional language code (e.g., 'ml' for Malayalam, 'ta' for Tamil)
    
    Returns:
        dict: {'text': transcribed_text, 'language': detected_language}
    """
    temp_path = None
    
    try:
        # Prepare file path (same as above)
        if hasattr(audio_file, 'temporary_file_path'):
            file_path = audio_file.temporary_file_path()
        elif hasattr(audio_file, 'path') and os.path.exists(audio_file.path):
            file_path = audio_file.path
        else:
            audio_file.seek(0)
            file_name = getattr(audio_file, 'name', 'audio.wav')
            file_ext = os.path.splitext(file_name)[1] or '.wav'
            
            with tempfile.NamedTemporaryFile(delete=False, suffix=file_ext) as tmp_file:
                for chunk in audio_file.chunks():
                    tmp_file.write(chunk)
                temp_path = tmp_file.name
            
            file_path = temp_path
        
        # Transcribe with language hint
        result = model.transcribe(file_path, language=language_code)
        
        return {
            'text': result["text"],
            'language': result.get("language", "unknown")
        }
    
    except Exception as e:
        logger.warning("Error in speech_to_text_with_language: %s", e)
        raise Exception(f"Failed to transcribe audio: {str(e)}")
    
    finally:
        if temp_path and os.path.exists(temp_path):
            try:
                os.unlink(temp_path)
            except:
                pass


# Optional: Add caching for better performance
from functools import lru_cache

logger = logging.getLogger(__name__)

@lru_cache(maxsize=100)
def get_cached_transcription(file_hash):
    """
    Cache transcriptions to avoid re-processing the same audio
    
    Note: This is just a placeholder. For production, use Redis or database caching.
    """
    pass

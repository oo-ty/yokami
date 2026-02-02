import logging
import time
from typing import Dict, List, Optional
from semanticscholar import SemanticScholar
from requests.exceptions import Timeout

logger = logging.getLogger(__name__)

from .db_manager import DatabaseManager

class SemanticScholarClient:
    def __init__(self, api_key: Optional[str] = None, db_manager: Optional[DatabaseManager] = None):
        self.sch = SemanticScholar(api_key=api_key)
        self.max_retries = 5
        self.base_delay = 2 if api_key else 5  # Faster retry with API key
        self.db = db_manager
        self.has_api_key = api_key is not None

    def _execute_with_retry(self, func, *args, **kwargs):
        """Generic retry wrapper with caching and exponential backoff."""
        # 1. Generate Cache Key (simplistic: func name + args + kwargs)
        # Note: func is a bound method, so str(func) includes the object instance which is not good for key
        # We'll use the method name and arguments
        method_name = func.__name__
        
        # Serialize arguments to create a unique key string
        # For simplicity, we assume the first arg (after self) is usually the ID/Query
        cache_key = f"S2:{method_name}:{str(args)}:{str(kwargs)}"
        
        # 2. Check Cache
        if self.db:
            cached = self.db.get_cached_response(cache_key)
            if cached:
                logger.info(f"Using cached response for {cache_key}")
                return cached

        # 3. Execute with Retry
        for attempt in range(self.max_retries):
            try:
                result = func(*args, **kwargs)
                
                # 4. Cache Success
                if self.db and result:
                     # Note: result might be a semantic scholar object, need to ensure it is serializable or we cache our wrapper's output
                     # The wrapper functions get_paper_details etc return Dicts. 
                     # But this _execute_with_retry wraps the raw API call which returns Objects.
                     # We can't easily cache the Objects directly in SQL/JSON.
                     # STRATEGY CHANGE: Cache at the get_paper_details level, not here.
                     pass
                     
                return result
            except Exception as e:
                # Check for 429 in error message or exception attributes
                is_rate_limit = "429" in str(e) or "Too Many Requests" in str(e)
                
                if attempt == self.max_retries - 1:
                    logger.error(f"Operation failed after {self.max_retries} attempts. Last error: {e}")
                    raise e
                
                # Calculate delay: base * 2^attempt + jitter
                delay = (self.base_delay * (2 ** attempt)) + (time.time() % 1)
                
                # If it's definitely a rate limit, double the delay to be safe
                if is_rate_limit:
                    delay *= 2
                    logger.warning(f"Rate limit hit (429). Waiting {delay:.2f}s before retry {attempt + 2}/{self.max_retries}...")
                else:
                    logger.warning(f"Error: {e}. Retrying in {delay:.2f}s ({attempt + 1}/{self.max_retries})...")
                
                time.sleep(delay)
        return None

    def get_paper_details(self, paper_id: str) -> Optional[Dict]:
        """
        Fetch details for a paper, including references and citations.
        paper_id can be S2ID, DOI, ArXivId, etc.
        """
        # Check Cache First
        if self.db:
            cached = self.db.get_cached_response(f"paper:{paper_id}")
            if cached:
                logger.info(f"Cache Hit for {paper_id}")
                return cached
                
        fields = [
            'paperId', 
            'title', 
            'abstract', 
            'year', 
            'venue', 
            'citationCount', 
            'url', 
            'externalIds',
            'authors',
            'authors.name',
            'authors.affiliations',
            # Include author info for citations and references
            'citations',
            'citations.paperId',
            'citations.title',
            'citations.abstract',
            'citations.year',
            'citations.venue',
            'citations.citationCount',
            'citations.authors',
            'references',
            'references.paperId',
            'references.title',
            'references.abstract',
            'references.year',
            'references.venue',
            'references.citationCount',
            'references.authors',
        ]
        
        try:
            paper = self._execute_with_retry(self.sch.get_paper, paper_id, fields=fields)
            if not paper:
                return None
            
            result = self._serialize_paper(paper)
            
            # Cache Result
            if self.db and result:
                self.db.cache_response(f"paper:{paper_id}", result)
                
            return result
        except Exception:
            return None

    def search_paper(self, query: str) -> Optional[Dict]:
        """Search for a paper by title/query and return the top result."""
        # Sanitize query: truncate if too long (Semantic Scholar limit)
        if len(query) > 200:
            query = query[:200]
            
        # Check Cache
        if self.db:
             cached = self.db.get_cached_response(f"search:{query}")
             if cached:
                 return cached
            
        try:
            results = self._execute_with_retry(self.sch.search_paper, query, limit=1, fields=['paperId', 'title', 'year'])
            if results and len(results) > 0:
                result = self._serialize_paper(results[0])
                # Cache
                if self.db and result:
                    self.db.cache_response(f"search:{query}", result)
                return result
        except Exception:
            pass
        return None

    def _serialize_paper(self, paper_obj) -> Dict:
        """Helper to convert S2 paper object to standard dictionary."""
        # Check if it's an object or a dict (wrapper behavior varies)
        if isinstance(paper_obj, dict):
            # Sometimes the wrapper returns a dict directly
            data = paper_obj
        else:
            # Sometimes it is an object that needs attributes accessed
            # We try to convert it to a dict first if it has a raw_data attribute
            if hasattr(paper_obj, 'raw_data'):
                data = paper_obj.raw_data
            else:
                # Fallback to getattr
                data = paper_obj

        # Safe access helper
        def get(obj, key, default=None):
            if isinstance(obj, dict):
                return obj.get(key, default)
            return getattr(obj, key, default)

        # Process authors with affiliations
        authors = []
        for author in (get(data, 'authors') or []):
            author_data = {
                'name': get(author, 'name'),
                'affiliations': get(author, 'affiliations') or []
            }
            authors.append(author_data)
        
        return {
            'paperId': get(data, 'paperId'),
            'title': get(data, 'title'),
            'abstract': get(data, 'abstract'),
            'year': get(data, 'year'),
            'venue': get(data, 'venue'),
            'citationCount': get(data, 'citationCount', 0),
            'url': get(data, 'url'),
            'citations': [self._simple_paper(c) for c in (get(data, 'citations') or []) if get(c, 'paperId')],
            'references': [self._simple_paper(r) for r in (get(data, 'references') or []) if get(r, 'paperId')],
            'externalIds': get(data, 'externalIds', {}),
            'authors': authors
        }

    def _simple_paper(self, p) -> Dict:
        """Minimal representation for linked papers."""
        def get(obj, key, default=None):
            if isinstance(obj, dict):
                return obj.get(key, default)
            return getattr(obj, key, default)

        # Process authors with affiliations
        authors = []
        for author in (get(p, 'authors') or []):
            author_data = {
                'name': get(author, 'name'),
                'affiliations': get(author, 'affiliations') or []
            }
            authors.append(author_data)

        return {
            'paperId': get(p, 'paperId'),
            'title': get(p, 'title'),
            'abstract': get(p, 'abstract'),
            'year': get(p, 'year'),
            'venue': get(p, 'venue'),
            'citationCount': get(p, 'citationCount', 0),
            'authors': authors
        }

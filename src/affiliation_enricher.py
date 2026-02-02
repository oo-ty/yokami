"""
Affiliation Enricher - Best effort author affiliation extraction.

Sources (in priority order):
1. Semantic Scholar API (already have this)
2. PDF content extraction (look for affiliation patterns)
3. Database domain mappings (populated via `python main.py init`)
4. DuckDuckGo web search (free, no API key needed)
"""

import logging
import re
import sqlite3
import time
from typing import Dict, List, Optional
import requests

logger = logging.getLogger(__name__)


class AffiliationEnricher:
    """
    Enriches paper author data with affiliation information.
    
    Uses domain mappings from database (populated via init command) with
    fallback to hardcoded mappings for common organizations.
    """
    
    # Minimal fallback for when DB is not initialized
    # Full list is in domain_fetcher.py and stored in DB
    FALLBACK_DOMAINS = {
        'google': 'Google', 'deepmind': 'DeepMind', 'openai': 'OpenAI',
        'anthropic': 'Anthropic', 'meta': 'Meta', 'microsoft': 'Microsoft',
        'nvidia': 'NVIDIA', 'tencent': 'Tencent', 'alibaba': 'Alibaba',
        'baidu': 'Baidu', 'bytedance': 'ByteDance', 'huawei': 'Huawei',
        'amazon': 'Amazon', 'apple': 'Apple', 'ibm': 'IBM',
        # Common universities
        'stanford': 'Stanford University', 'mit': 'MIT', 'berkeley': 'UC Berkeley',
        'cmu': 'Carnegie Mellon University', 'harvard': 'Harvard University',
    }
    
    def __init__(self, db_manager=None, db_path: str = "data/citations.db"):
        self.db = db_manager
        self.db_path = db_path
        self._domain_cache: Optional[Dict[str, str]] = None
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
        })
    
    def _get_domain_mappings(self) -> Dict[str, str]:
        """
        Get domain -> organization mappings from database.
        Falls back to hardcoded mappings if DB not available.
        """
        if self._domain_cache is not None:
            return self._domain_cache
        
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            cursor.execute('SELECT domain, organization FROM domain_mappings')
            results = cursor.fetchall()
            conn.close()
            
            if results:
                self._domain_cache = {row[0]: row[1] for row in results}
                logger.debug(f"Loaded {len(self._domain_cache)} domain mappings from DB")
                return self._domain_cache
        except Exception as e:
            logger.debug(f"Could not load domain mappings from DB: {e}")
        
        # Fallback to hardcoded
        self._domain_cache = self.FALLBACK_DOMAINS.copy()
        return self._domain_cache
    
    def _lookup_domain(self, domain: str) -> Optional[str]:
        """Look up organization from domain."""
        mappings = self._get_domain_mappings()
        return mappings.get(domain.lower())
    
    def enrich_paper_affiliations(
        self, 
        paper_id: str, 
        authors: List[Dict],
        pdf_text: Optional[str] = None
    ) -> List[Dict]:
        """
        Enrich author list with affiliations from multiple sources.
        
        Args:
            paper_id: Paper ID for caching
            authors: List of {'name': str, 'affiliations': list} dicts
            pdf_text: Optional PDF full text for extraction
            
        Returns:
            Updated authors list with enriched affiliations
        """
        if not authors:
            return authors
        
        enriched = []
        
        # First, try to extract organization from PDF header (applies to all authors)
        org_from_pdf = None
        if pdf_text:
            org_from_pdf = self._extract_org_from_header(pdf_text)
            if org_from_pdf:
                logger.info(f"Found organization from PDF: {org_from_pdf}")
        
        for author in authors:
            name = author.get('name', '')
            affiliations = author.get('affiliations', []) or []
            
            # Skip if already has affiliations
            if affiliations:
                enriched.append(author)
                continue
            
            # Try to find affiliations
            found_affil = None
            
            # 1. Use PDF organization if found
            if org_from_pdf and not found_affil:
                found_affil = org_from_pdf
            
            # 2. Try PDF content extraction for specific author
            if pdf_text and not found_affil:
                found_affil = self._extract_from_pdf(name, pdf_text)
            
            # 3. Try DuckDuckGo search (only for first few authors to avoid rate limits)
            if not found_affil and len(enriched) < 3:
                found_affil = self._search_duckduckgo(name)
            
            if found_affil:
                author = dict(author)
                author['affiliations'] = [found_affil]
                logger.info(f"Found affiliation for {name}: {found_affil}")
            
            enriched.append(author)
        
        return enriched
    
    def _extract_org_from_header(self, pdf_text: str) -> Optional[str]:
        """
        Extract organization/institution from PDF header.
        Looks for email domains, team names, and explicit affiliation markers.
        Uses domain mappings from database for lookups.
        """
        if not pdf_text:
            return None
        
        header = pdf_text[:3000]
        
        # 1. Look for email domain (often indicates organization)
        email_match = re.search(r'[\w.+-]+@([\w-]+)\.(com|org|edu|ac\.\w+|cn|io|edu\.\w+)', header)
        if email_match:
            email_domain = email_match.group(1).lower()
            email_tld = email_match.group(2).lower()
            
            # Look up organization from domain mappings (DB or fallback)
            org = self._lookup_domain(email_domain)
            if org:
                # Check for team name first (must be on single line, 1-5 words before "Team")
                team_match = re.search(
                    r'([A-Z][a-zA-Z0-9-]+(?:[^\S\n]+[A-Z][a-zA-Z0-9-]+){0,4}[^\S\n]+Team)(?:[^a-zA-Z0-9]|$)',
                    header
                )
                if team_match:
                    return f"{team_match.group(1)} @ {org}"
                return org
            
            # Handle .edu domains - try to find university name in header
            if email_tld == 'edu' or email_tld.startswith('edu.') or email_tld.startswith('ac.'):
                uni_match = re.search(
                    r'([A-Z][a-zA-Z\s]+(?:University|Institute of Technology|College))',
                    header
                )
                if uni_match:
                    return uni_match.group(1).strip()
        
        # 2. Look for "Team" patterns without known domain (single line only)
        team_match = re.search(
            r'([A-Z][a-zA-Z0-9-]+(?:[^\S\n]+[A-Z][a-zA-Z0-9-]+){0,4}[^\S\n]+Team)(?:[^a-zA-Z0-9]|$)',
            header
        )
        if team_match:
            return team_match.group(1)
        
        # 3. Look for explicit institution names (University, Institute, Laboratory)
        institution_patterns = [
            r'([A-Z][a-zA-Z\s]+(?:University|Institute of Technology|Laboratory|College))',
            r'([A-Z][a-zA-Z\s]+Artificial Intelligence[a-zA-Z\s]*(?:Laboratory|Lab|Center|Institute)?)',
            r'([A-Z][a-zA-Z\s]+(?:Research|AI)[^\n,]*(?:Lab|Center|Institute))',
        ]
        
        for pattern in institution_patterns:
            match = re.search(pattern, header)
            if match:
                org = match.group(1).strip()
                org = re.sub(r'\s+', ' ', org)
                if len(org) > 5 and len(org) < 60:
                    # Skip if it looks like a title
                    title_words = ['learning', 'training', 'model', 'neural', 'language', 'vision', 'attention']
                    if not any(w in org.lower() for w in title_words):
                        return org
        
        return None
    
    def _extract_from_pdf(self, author_name: str, pdf_text: str) -> Optional[str]:
        """
        Extract affiliation from PDF text by looking for patterns near author name.
        Academic papers often have affiliations listed after author names.
        """
        if not pdf_text or not author_name:
            return None
        
        # Get first 3000 chars (usually contains author info)
        header_text = pdf_text[:3000]
        
        # Common affiliation patterns
        # Look for: "Author Name, University of X" or "Author Name¹ ... ¹University of X"
        
        # Try to find author name
        name_parts = author_name.split()
        if len(name_parts) < 2:
            return None
        
        last_name = name_parts[-1]
        
        # Pattern 1: Name followed by affiliation on same/next line
        # e.g., "John Doe, Stanford University"
        pattern1 = re.compile(
            rf'{re.escape(last_name)}[,\s]+([A-Z][a-zA-Z\s]+(?:University|Institute|Lab|College|Center|Centre|Corporation|Inc|Ltd|Research|Google|Microsoft|Meta|OpenAI|DeepMind|Anthropic)[a-zA-Z\s,]*)',
            re.IGNORECASE
        )
        
        match = pattern1.search(header_text)
        if match:
            affil = match.group(1).strip()
            # Clean up
            affil = re.sub(r'\s+', ' ', affil)
            affil = affil.rstrip(',.')
            if len(affil) > 10 and len(affil) < 100:
                return affil
        
        # Pattern 2: Look for institution names in the header
        institutions = re.findall(
            r'([A-Z][a-zA-Z\s]+(?:University|Institute|Lab|College|Center|Corporation|Research))',
            header_text
        )
        
        # Return most common institution if found (likely the paper's origin)
        if institutions:
            from collections import Counter
            common = Counter(institutions).most_common(1)
            if common:
                return common[0][0].strip()
        
        return None
    
    def _search_duckduckgo(self, author_name: str) -> Optional[str]:
        """
        Search DuckDuckGo for author affiliation.
        Uses the instant answer API which is free.
        """
        if not author_name:
            return None
        
        try:
            # DuckDuckGo instant answer API
            query = f"{author_name} researcher affiliation"
            url = "https://api.duckduckgo.com/"
            params = {
                'q': query,
                'format': 'json',
                'no_html': 1,
                'skip_disambig': 1
            }
            
            response = self.session.get(url, params=params, timeout=5)
            
            if response.status_code == 200:
                data = response.json()
                
                # Check Abstract field
                abstract = data.get('Abstract', '')
                if abstract:
                    # Look for institution mentions
                    institutions = re.findall(
                        r'([A-Z][a-zA-Z\s]+(?:University|Institute|Lab|College|Center|Corporation))',
                        abstract
                    )
                    if institutions:
                        return institutions[0].strip()
                
                # Check RelatedTopics
                for topic in data.get('RelatedTopics', [])[:3]:
                    text = topic.get('Text', '')
                    if any(kw in text.lower() for kw in ['professor', 'researcher', 'scientist']):
                        institutions = re.findall(
                            r'([A-Z][a-zA-Z\s]+(?:University|Institute|Lab|College))',
                            text
                        )
                        if institutions:
                            return institutions[0].strip()
            
            # Small delay to be respectful
            time.sleep(0.3)
            
        except Exception as e:
            logger.debug(f"DuckDuckGo search failed for {author_name}: {e}")
        
        return None
    
    def enrich_from_pdf_header(self, pdf_text: str) -> Dict[str, str]:
        """
        Extract author-affiliation mapping from PDF header/first page.
        Returns dict of {author_name: affiliation}
        """
        if not pdf_text:
            return {}
        
        header = pdf_text[:4000]
        mappings = {}
        
        # Look for common patterns:
        # 1. Numbered affiliations: "John Doe¹, Jane Smith²" + "¹Stanford, ²MIT"
        # 2. Direct affiliations: "John Doe (Stanford University)"
        
        # Pattern: Name (Institution)
        paren_pattern = re.compile(
            r'([A-Z][a-z]+\s+[A-Z][a-z]+)\s*\(([^)]+(?:University|Institute|Lab|College|Center)[^)]*)\)',
            re.IGNORECASE
        )
        
        for match in paren_pattern.finditer(header):
            name = match.group(1).strip()
            affil = match.group(2).strip()
            if len(affil) > 5:
                mappings[name] = affil
        
        return mappings

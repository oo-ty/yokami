"""
Domain Fetcher - Fetch and maintain organization domain mappings from web sources.

Sources:
1. AI Companies: Wikipedia list of AI companies, Crunchbase top AI companies
2. Universities: QS World Rankings, Times Higher Education, ARWU (Shanghai Ranking)

This module fetches domain mappings and stores them in the database for use
by the affiliation enricher.
"""

import json
import logging
import re
import sqlite3
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import requests

logger = logging.getLogger(__name__)


class DomainFetcher:
    """Fetches and manages organization domain mappings."""
    
    # Fallback data if web fetch fails
    FALLBACK_COMPANIES = {
        'google': 'Google',
        'deepmind': 'DeepMind', 
        'openai': 'OpenAI',
        'anthropic': 'Anthropic',
        'meta': 'Meta',
        'microsoft': 'Microsoft',
        'nvidia': 'NVIDIA',
        'amazon': 'Amazon',
        'apple': 'Apple',
        'ibm': 'IBM',
        'tencent': 'Tencent',
        'alibaba': 'Alibaba',
        'baidu': 'Baidu',
        'bytedance': 'ByteDance',
        'huawei': 'Huawei',
        'samsung': 'Samsung',
        'intel': 'Intel',
        'amd': 'AMD',
        'qualcomm': 'Qualcomm',
        'salesforce': 'Salesforce',
        'adobe': 'Adobe',
        'oracle': 'Oracle',
        'uber': 'Uber',
        'lyft': 'Lyft',
        'tesla': 'Tesla',
        'xai': 'xAI',
        'cohere': 'Cohere',
        'stability': 'Stability AI',
        'mistral': 'Mistral AI',
        'inflection': 'Inflection AI',
        'character': 'Character.AI',
        'runway': 'Runway',
        'midjourney': 'Midjourney',
        'huggingface': 'Hugging Face',
        'databricks': 'Databricks',
        'scale': 'Scale AI',
        'anyscale': 'Anyscale',
        'weights': 'Weights & Biases',
        'together': 'Together AI',
        'replicate': 'Replicate',
        'modal': 'Modal',
        'perplexity': 'Perplexity AI',
    }
    
    FALLBACK_UNIVERSITIES = {
        # US
        'stanford': 'Stanford University',
        'mit': 'MIT',
        'berkeley': 'UC Berkeley',
        'cmu': 'Carnegie Mellon University',
        'harvard': 'Harvard University',
        'princeton': 'Princeton University',
        'cornell': 'Cornell University',
        'columbia': 'Columbia University',
        'yale': 'Yale University',
        'nyu': 'New York University',
        'ucla': 'UCLA',
        'uw': 'University of Washington',
        'umich': 'University of Michigan',
        'gatech': 'Georgia Tech',
        'illinois': 'UIUC',
        'utexas': 'UT Austin',
        'upenn': 'University of Pennsylvania',
        'usc': 'USC',
        'caltech': 'Caltech',
        'jhu': 'Johns Hopkins University',
        'wisc': 'University of Wisconsin',
        'umd': 'University of Maryland',
        'purdue': 'Purdue University',
        'northwestern': 'Northwestern University',
        'duke': 'Duke University',
        'brown': 'Brown University',
        # UK
        'ox': 'Oxford University',
        'cam': 'Cambridge University',
        'imperial': 'Imperial College London',
        'ucl': 'UCL',
        'ed': 'University of Edinburgh',
        'manchester': 'University of Manchester',
        # Europe
        'eth': 'ETH Zurich',
        'epfl': 'EPFL',
        'mpi': 'Max Planck Institute',
        'inria': 'INRIA',
        'tu-berlin': 'TU Berlin',
        'tu-munich': 'TU Munich',
        'kit': 'KIT',
        'rwth-aachen': 'RWTH Aachen',
        'uva': 'University of Amsterdam',
        'kuleuven': 'KU Leuven',
        # Asia
        'tsinghua': 'Tsinghua University',
        'pku': 'Peking University',
        'fudan': 'Fudan University',
        'sjtu': 'Shanghai Jiao Tong University',
        'zju': 'Zhejiang University',
        'nus': 'National University of Singapore',
        'ntu': 'Nanyang Technological University',
        'hku': 'University of Hong Kong',
        'cuhk': 'Chinese University of Hong Kong',
        'kaist': 'KAIST',
        'snu': 'Seoul National University',
        'u-tokyo': 'University of Tokyo',
        'kyoto-u': 'Kyoto University',
        'iitb': 'IIT Bombay',
        'iitd': 'IIT Delhi',
        # Australia
        'unimelb': 'University of Melbourne',
        'unsw': 'UNSW Sydney',
        'anu': 'Australian National University',
        # Canada
        'utoronto': 'University of Toronto',
        'mcgill': 'McGill University',
        'ubc': 'University of British Columbia',
        'uwaterloo': 'University of Waterloo',
        'mila': 'Mila Quebec AI Institute',
        # Israel
        'technion': 'Technion',
        'huji': 'Hebrew University',
        'tau': 'Tel Aviv University',
        'weizmann': 'Weizmann Institute',
    }

    def __init__(self, db_path: str = "data/citations.db"):
        self.db_path = db_path
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
        })
    
    def init_db(self):
        """Create the domain_mappings table if it doesn't exist."""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS domain_mappings (
                domain TEXT PRIMARY KEY,
                organization TEXT NOT NULL,
                org_type TEXT NOT NULL,  -- 'company' or 'university'
                source TEXT,             -- where the data came from
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        
        conn.commit()
        conn.close()
        logger.info("Domain mappings table initialized")
    
    def fetch_ai_companies_from_web(self) -> Dict[str, str]:
        """
        Fetch AI companies from web sources.
        Uses Wikipedia's list of AI companies as a starting point.
        """
        companies = {}
        
        try:
            # Try Wikipedia API for AI companies
            url = "https://en.wikipedia.org/w/api.php"
            params = {
                'action': 'query',
                'titles': 'List_of_artificial_intelligence_companies',
                'prop': 'revisions',
                'rvprop': 'content',
                'format': 'json',
                'rvslots': 'main'
            }
            
            response = self.session.get(url, params=params, timeout=10)
            if response.status_code == 200:
                data = response.json()
                pages = data.get('query', {}).get('pages', {})
                for page_id, page in pages.items():
                    if 'revisions' in page:
                        content = page['revisions'][0]['slots']['main']['*']
                        # Extract company names from wiki markup
                        # Look for patterns like [[Company Name]] or {{Company|name}}
                        wiki_links = re.findall(r'\[\[([^\]|]+)', content)
                        for link in wiki_links:
                            # Filter to likely company names
                            if any(x in link.lower() for x in ['ai', 'intelligence', 'tech', 'labs', 'research']):
                                # Convert to domain
                                domain = re.sub(r'[^a-z0-9]', '', link.lower())
                                if len(domain) > 2:
                                    companies[domain] = link
                
                logger.info(f"Fetched {len(companies)} AI companies from Wikipedia")
        except Exception as e:
            logger.warning(f"Failed to fetch AI companies from Wikipedia: {e}")
        
        # Merge with fallback (fallback takes precedence for known companies)
        companies.update(self.FALLBACK_COMPANIES)
        return companies
    
    def fetch_universities_from_web(self) -> Dict[str, str]:
        """
        Fetch top universities from web sources.
        Uses QS rankings data if available.
        """
        universities = {}
        
        try:
            # Try to get QS rankings (they have a public API endpoint)
            # This is a simplified approach - in production you might scrape or use official API
            url = "https://www.topuniversities.com/sites/default/files/qs-rankings-data/en/3740566.txt"
            
            response = self.session.get(url, timeout=10)
            if response.status_code == 200:
                try:
                    data = response.json()
                    for uni in data.get('data', [])[:200]:  # Top 200
                        name = uni.get('title', '').strip()
                        if name:
                            # Extract likely domain from university name
                            # e.g., "Massachusetts Institute of Technology" -> "mit"
                            domain = self._guess_domain_from_name(name)
                            if domain:
                                universities[domain] = name
                    
                    logger.info(f"Fetched {len(universities)} universities from QS rankings")
                except json.JSONDecodeError:
                    logger.warning("QS rankings response was not valid JSON")
        except Exception as e:
            logger.warning(f"Failed to fetch universities from QS: {e}")
        
        # Merge with fallback
        universities.update(self.FALLBACK_UNIVERSITIES)
        return universities
    
    def _guess_domain_from_name(self, name: str) -> Optional[str]:
        """
        Guess email domain from university name.
        e.g., "Stanford University" -> "stanford"
        """
        name_lower = name.lower()
        
        # Known abbreviations
        abbrev_map = {
            'massachusetts institute of technology': 'mit',
            'california institute of technology': 'caltech',
            'university of california, berkeley': 'berkeley',
            'university of california, los angeles': 'ucla',
            'university of california, san diego': 'ucsd',
            'georgia institute of technology': 'gatech',
            'carnegie mellon university': 'cmu',
            'new york university': 'nyu',
            'university of southern california': 'usc',
            'johns hopkins university': 'jhu',
            'eth zurich': 'eth',
            'university of oxford': 'ox',
            'university of cambridge': 'cam',
            'imperial college london': 'imperial',
            'university college london': 'ucl',
            'national university of singapore': 'nus',
            'nanyang technological university': 'ntu',
        }
        
        if name_lower in abbrev_map:
            return abbrev_map[name_lower]
        
        # Extract first significant word
        words = re.findall(r'[a-z]+', name_lower)
        if words:
            # Skip common words
            skip = {'university', 'of', 'the', 'and', 'institute', 'college', 'school'}
            for word in words:
                if word not in skip and len(word) > 2:
                    return word
        
        return None
    
    def populate_from_web(self) -> Tuple[int, int]:
        """
        Fetch domain mappings from web and store in database.
        Returns (num_companies, num_universities) added.
        """
        self.init_db()
        
        companies = self.fetch_ai_companies_from_web()
        universities = self.fetch_universities_from_web()
        
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        company_count = 0
        for domain, org in companies.items():
            try:
                cursor.execute('''
                    INSERT OR REPLACE INTO domain_mappings 
                    (domain, organization, org_type, source, updated_at)
                    VALUES (?, ?, 'company', 'web_fetch', CURRENT_TIMESTAMP)
                ''', (domain, org))
                company_count += 1
            except Exception as e:
                logger.warning(f"Failed to insert company {domain}: {e}")
        
        uni_count = 0
        for domain, org in universities.items():
            try:
                cursor.execute('''
                    INSERT OR REPLACE INTO domain_mappings 
                    (domain, organization, org_type, source, updated_at)
                    VALUES (?, ?, 'university', 'web_fetch', CURRENT_TIMESTAMP)
                ''', (domain, org))
                uni_count += 1
            except Exception as e:
                logger.warning(f"Failed to insert university {domain}: {e}")
        
        conn.commit()
        conn.close()
        
        logger.info(f"Populated {company_count} companies and {uni_count} universities")
        return company_count, uni_count
    
    def populate_from_fallback(self) -> Tuple[int, int]:
        """
        Populate database with fallback data only (no web fetch).
        Useful for offline mode or when web sources are unavailable.
        """
        self.init_db()
        
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        company_count = 0
        for domain, org in self.FALLBACK_COMPANIES.items():
            cursor.execute('''
                INSERT OR REPLACE INTO domain_mappings 
                (domain, organization, org_type, source, updated_at)
                VALUES (?, ?, 'company', 'fallback', CURRENT_TIMESTAMP)
            ''', (domain, org))
            company_count += 1
        
        uni_count = 0
        for domain, org in self.FALLBACK_UNIVERSITIES.items():
            cursor.execute('''
                INSERT OR REPLACE INTO domain_mappings 
                (domain, organization, org_type, source, updated_at)
                VALUES (?, ?, 'university', 'fallback', CURRENT_TIMESTAMP)
            ''', (domain, org))
            uni_count += 1
        
        conn.commit()
        conn.close()
        
        logger.info(f"Populated {company_count} companies and {uni_count} universities from fallback")
        return company_count, uni_count
    
    def get_organization(self, domain: str) -> Optional[str]:
        """Look up organization name from domain."""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute(
            'SELECT organization FROM domain_mappings WHERE domain = ?',
            (domain.lower(),)
        )
        result = cursor.fetchone()
        conn.close()
        
        return result[0] if result else None
    
    def get_all_mappings(self) -> Dict[str, str]:
        """Get all domain -> organization mappings."""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute('SELECT domain, organization FROM domain_mappings')
        results = cursor.fetchall()
        conn.close()
        
        return {row[0]: row[1] for row in results}
    
    def get_stats(self) -> Dict[str, int]:
        """Get statistics about stored mappings."""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute('''
            SELECT org_type, COUNT(*) 
            FROM domain_mappings 
            GROUP BY org_type
        ''')
        results = cursor.fetchall()
        conn.close()
        
        return {row[0]: row[1] for row in results}


def setup_domains(db_path: str = "data/citations.db", use_web: bool = True) -> Dict[str, int]:
    """
    One-time setup to populate domain mappings.
    
    Args:
        db_path: Path to SQLite database
        use_web: Whether to fetch from web (falls back to local data if fails)
    
    Returns:
        Dict with counts of companies and universities added
    """
    fetcher = DomainFetcher(db_path)
    
    if use_web:
        try:
            companies, universities = fetcher.populate_from_web()
        except Exception as e:
            logger.warning(f"Web fetch failed, using fallback: {e}")
            companies, universities = fetcher.populate_from_fallback()
    else:
        companies, universities = fetcher.populate_from_fallback()
    
    return {'companies': companies, 'universities': universities}


if __name__ == "__main__":
    # CLI for manual setup
    import argparse
    
    logging.basicConfig(level=logging.INFO)
    
    parser = argparse.ArgumentParser(description="Setup domain mappings for affiliation enrichment")
    parser.add_argument("--db", default="data/citations.db", help="Database path")
    parser.add_argument("--offline", action="store_true", help="Use fallback data only, no web fetch")
    parser.add_argument("--stats", action="store_true", help="Show current statistics")
    
    args = parser.parse_args()
    
    fetcher = DomainFetcher(args.db)
    
    if args.stats:
        stats = fetcher.get_stats()
        print(f"Current mappings: {stats}")
    else:
        result = setup_domains(args.db, use_web=not args.offline)
        print(f"Setup complete: {result['companies']} companies, {result['universities']} universities")

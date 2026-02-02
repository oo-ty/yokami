import sqlite3
import json
import logging
import os
from typing import Optional, List, Dict, Tuple
from datetime import datetime

logger = logging.getLogger(__name__)

class DatabaseManager:
    def __init__(self, db_path: str = "data/citations.db"):
        # Fix: Ensure absolute path or correct relative path
        if not os.path.isabs(db_path):
             # If running from project root, data is likely in citation-graph/data
             # But the default is "data/citations.db".
             # Let's try to find the data folder or create it in the CWD.
             if not os.path.exists(os.path.dirname(db_path)) and os.path.exists("citation-graph/data"):
                 db_path = "citation-graph/data/citations.db"
                 
        self.db_path = db_path
        os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
        self._init_db()

    def _init_db(self):
        """Initialize SQLite database with required tables."""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        # Papers table
        cursor.execute('''
        CREATE TABLE IF NOT EXISTS papers (
            id TEXT PRIMARY KEY,  -- Semantic Scholar ID (S2ID) or ArXiv ID
            title TEXT,
            abstract TEXT,
            year INTEGER,
            venue TEXT,
            citation_count INTEGER,
            openreview_id TEXT,
            openreview_status TEXT,  -- Accepted, Rejected, Submitted, Unknown
            openreview_venue TEXT,
            url TEXT,
            authors JSON,  -- List of {name, affiliations} dicts
            processed_date DATETIME,
            raw_metadata JSON
        )
        ''')

        # Citations table (Directed edges: source -> target)
        cursor.execute('''
        CREATE TABLE IF NOT EXISTS citations (
            source_id TEXT,
            target_id TEXT,
            PRIMARY KEY (source_id, target_id),
            FOREIGN KEY (source_id) REFERENCES papers(id),
            FOREIGN KEY (target_id) REFERENCES papers(id)
        )
        ''')
        
        # API Cache table
        cursor.execute('''
        CREATE TABLE IF NOT EXISTS api_cache (
            url TEXT PRIMARY KEY,
            response JSON,
            timestamp DATETIME
        )
        ''')
        
        conn.commit()
        conn.close()

    def get_cached_response(self, url: str) -> Optional[Dict]:
        """Retrieve cached API response if it exists."""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        try:
            cursor.execute('SELECT response FROM api_cache WHERE url = ?', (url,))
            row = cursor.fetchone()
            if row:
                return json.loads(row[0])
        except Exception:
            pass
        finally:
            conn.close()
        return None

    def cache_response(self, url: str, response: Dict):
        """Store API response in cache."""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        try:
            cursor.execute('''
            INSERT INTO api_cache (url, response, timestamp) 
            VALUES (?, ?, ?)
            ON CONFLICT(url) DO UPDATE SET
                response=excluded.response,
                timestamp=excluded.timestamp
            ''', (url, json.dumps(response), datetime.now()))
            conn.commit()
        except Exception as e:
            logger.error(f"Failed to cache response for {url}: {e}")
        finally:
            conn.close()

    def add_paper(self, paper_data: Dict):
        """Insert or update a paper record."""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        # Basic fields
        paper_id = paper_data.get('paperId')
        if not paper_id:
            logger.warning("Attempted to add paper without ID")
            return

        try:
            cursor.execute('''
            INSERT INTO papers (
                id, title, abstract, year, venue, citation_count, url, authors, processed_date, raw_metadata
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                title=excluded.title,
                abstract=excluded.abstract,
                year=excluded.year,
                venue=excluded.venue,
                citation_count=excluded.citation_count,
                url=excluded.url,
                authors=excluded.authors,
                raw_metadata=excluded.raw_metadata
            ''', (
                paper_id,
                paper_data.get('title'),
                paper_data.get('abstract'),
                paper_data.get('year'),
                paper_data.get('venue'),
                paper_data.get('citationCount'),
                paper_data.get('url'),
                json.dumps(paper_data.get('authors', [])),
                datetime.now(),
                json.dumps(paper_data)
            ))
            conn.commit()
        except Exception as e:
            logger.error(f"Error adding paper {paper_id}: {e}")
        finally:
            conn.close()

    def update_openreview_info(self, paper_id: str, status: str, venue: str):
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        cursor.execute('''
            UPDATE papers 
            SET openreview_status = ?, openreview_venue = ?
            WHERE id = ?
        ''', (status, venue, paper_id))
        conn.commit()
        conn.close()

    def add_citation(self, source_id: str, target_id: str):
        """Add a directed edge from source to target."""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        try:
            cursor.execute('INSERT OR IGNORE INTO citations (source_id, target_id) VALUES (?, ?)', 
                          (source_id, target_id))
            conn.commit()
        except Exception as e:
            logger.error(f"Error linking {source_id} -> {target_id}: {e}")
        finally:
            conn.close()

    def get_paper(self, paper_id: str) -> Optional[Dict]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute('SELECT * FROM papers WHERE id = ?', (paper_id,))
        row = cursor.fetchone()
        conn.close()
        if row:
            paper = dict(row)
            # Parse authors JSON
            if paper.get('authors'):
                try:
                    paper['authors'] = json.loads(paper['authors'])
                except (json.JSONDecodeError, TypeError):
                    paper['authors'] = []
            return paper
        return None

    def get_all_papers(self) -> List[Dict]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute('SELECT * FROM papers')
        rows = cursor.fetchall()
        conn.close()
        return [self._parse_paper_row(row) for row in rows]

    def _parse_paper_row(self, row) -> Dict:
        """Convert a database row to a paper dict with parsed JSON fields."""
        paper = dict(row)
        if paper.get('authors'):
            try:
                paper['authors'] = json.loads(paper['authors'])
            except (json.JSONDecodeError, TypeError):
                paper['authors'] = []
        return paper

    def get_all_citations(self) -> List[Tuple[str, str]]:
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        cursor.execute('SELECT source_id, target_id FROM citations')
        rows = cursor.fetchall()
        conn.close()
        return rows

    def get_related_papers(self, root_id: str) -> List[Dict]:
        """
        Get papers that are directly connected to the root paper via citations.
        Returns papers that either cite the root or are cited by the root.
        """
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        
        # Get papers that the root cites (references)
        # and papers that cite the root (citations)
        cursor.execute('''
            SELECT DISTINCT p.* FROM papers p
            WHERE p.id IN (
                SELECT target_id FROM citations WHERE source_id = ?
                UNION
                SELECT source_id FROM citations WHERE target_id = ?
            )
            AND p.id != ?
        ''', (root_id, root_id, root_id))
        
        rows = cursor.fetchall()
        conn.close()
        return [dict(row) for row in rows]

    def get_related_papers_with_direction(self, root_id: str) -> List[Dict]:
        """
        Get papers with citation direction relative to root paper.
        
        Returns papers with an additional 'citation_direction' field:
        - 'references': root paper cites this paper (it's a reference)
        - 'cited_by': this paper cites the root paper
        - 'both': bidirectional citation
        """
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        
        # Papers that root cites (references in the root paper)
        cursor.execute('''
            SELECT target_id FROM citations WHERE source_id = ?
        ''', (root_id,))
        references = {row[0] for row in cursor.fetchall()}
        
        # Papers that cite the root
        cursor.execute('''
            SELECT source_id FROM citations WHERE target_id = ?
        ''', (root_id,))
        cited_by = {row[0] for row in cursor.fetchall()}
        
        # Get all related paper IDs
        all_related = references | cited_by
        all_related.discard(root_id)
        
        if not all_related:
            conn.close()
            return []
        
        # Fetch paper details
        placeholders = ','.join('?' * len(all_related))
        cursor.execute(f'''
            SELECT * FROM papers WHERE id IN ({placeholders})
        ''', list(all_related))
        
        rows = cursor.fetchall()
        conn.close()
        
        # Add direction info
        result = []
        for row in rows:
            paper = self._parse_paper_row(row)
            pid = paper['id']
            if pid in references and pid in cited_by:
                paper['citation_direction'] = 'both'
            elif pid in references:
                paper['citation_direction'] = 'references'
            else:
                paper['citation_direction'] = 'cited_by'
            result.append(paper)
        
        return result

    def get_citation_stats(self, root_id: str) -> Dict:
        """Get citation statistics for the root paper."""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        # Count references (papers the root cites)
        cursor.execute('''
            SELECT COUNT(*) FROM citations WHERE source_id = ?
        ''', (root_id,))
        num_references = cursor.fetchone()[0]
        
        # Count citations (papers that cite the root)
        cursor.execute('''
            SELECT COUNT(*) FROM citations WHERE target_id = ?
        ''', (root_id,))
        num_cited_by = cursor.fetchone()[0]
        
        conn.close()
        
        return {
            'num_references': num_references,
            'num_cited_by': num_cited_by,
            'total_related': num_references + num_cited_by
        }

    def get_data_completeness(self) -> Dict:
        """Get data completeness statistics for all papers."""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        # Total papers
        cursor.execute('SELECT COUNT(*) FROM papers')
        total = cursor.fetchone()[0]
        
        # Papers with abstract
        cursor.execute('SELECT COUNT(*) FROM papers WHERE abstract IS NOT NULL AND abstract != ""')
        with_abstract = cursor.fetchone()[0]
        
        # Papers with authors
        cursor.execute('SELECT COUNT(*) FROM papers WHERE authors IS NOT NULL AND authors != "[]" AND authors != ""')
        with_authors = cursor.fetchone()[0]
        
        # Papers with affiliations (need to check JSON)
        cursor.execute('SELECT authors FROM papers WHERE authors IS NOT NULL')
        rows = cursor.fetchall()
        with_affiliations = 0
        for row in rows:
            try:
                authors = json.loads(row[0]) if row[0] else []
                if any(a.get('affiliations') for a in authors if isinstance(a, dict)):
                    with_affiliations += 1
            except:
                pass
        
        conn.close()
        
        return {
            'total': total,
            'with_abstract': with_abstract,
            'with_authors': with_authors,
            'with_affiliations': with_affiliations,
            'abstract_pct': round(100 * with_abstract / total, 1) if total else 0,
            'authors_pct': round(100 * with_authors / total, 1) if total else 0,
            'affiliations_pct': round(100 * with_affiliations / total, 1) if total else 0,
        }

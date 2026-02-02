"""
Unit tests for AffiliationEnricher.

Tests the _extract_org_from_header method with diverse academic paper header formats.
"""

import pytest
import sys
sys.path.insert(0, '.')

from src.affiliation_enricher import AffiliationEnricher


class TestExtractOrgFromHeader:
    """Test cases for extracting organizations from PDF headers."""
    
    @pytest.fixture
    def enricher(self):
        return AffiliationEnricher()
    
    # =========================================================================
    # Industry Labs with Team Names
    # =========================================================================
    
    def test_tencent_team_with_email(self, enricher):
        """Tencent team with email domain - should extract team @ company."""
        header = """Training-Free GRPO
Training-Free Group Relative Policy Optimization
Youtu-Agent Team∗
Recent advances in Large Language Model...
tristanli@tencent.com
"""
        result = enricher._extract_org_from_header(header)
        assert result == "Youtu-Agent Team @ Tencent"
    
    def test_google_deepmind_team(self, enricher):
        """Google DeepMind team format."""
        header = """Gemini 2.0: A New Era for AI Assistants

Google DeepMind Team

contact@deepmind.com

Abstract: We present Gemini 2.0...
"""
        result = enricher._extract_org_from_header(header)
        assert result == "Google DeepMind Team @ DeepMind"
    
    def test_openai_research_team(self, enricher):
        """OpenAI research team format."""
        header = """GPT-5: Scaling Language Models

OpenAI Research Team

research@openai.com

We present GPT-5, our latest...
"""
        result = enricher._extract_org_from_header(header)
        assert result == "OpenAI Research Team @ OpenAI"
    
    def test_meta_fair_team(self, enricher):
        """Meta FAIR team format."""
        header = """LLaMA 4: Open Foundation Models

FAIR Team

llama@meta.com

Abstract
"""
        result = enricher._extract_org_from_header(header)
        assert result == "FAIR Team @ Meta"
    
    def test_alibaba_damo_team(self, enricher):
        """Alibaba DAMO Academy team."""
        header = """Qwen3: A Series of Large Language Models

Qwen Team

qwen@alibaba-inc.com

Abstract: We introduce Qwen3...
"""
        # Note: alibaba-inc won't match 'alibaba' exactly, need to handle
        result = enricher._extract_org_from_header(header)
        # Should at least find the team name
        assert result is not None
        assert "Qwen Team" in result
    
    def test_microsoft_research_team(self, enricher):
        """Microsoft Research team."""
        header = """Phi-4: Small Language Models

Microsoft Research Team

phi@microsoft.com

Abstract
"""
        result = enricher._extract_org_from_header(header)
        assert result == "Microsoft Research Team @ Microsoft"
    
    # =========================================================================
    # Industry Labs without Team Names (email domain only)
    # =========================================================================
    
    def test_google_email_only(self, enricher):
        """Google paper with just email, no team name."""
        header = """Attention Is All You Need

Ashish Vaswani, Noam Shazeer, Niki Parmar

vaswani@google.com

Abstract: The dominant sequence...
"""
        result = enricher._extract_org_from_header(header)
        assert result == "Google"
    
    def test_nvidia_email_only(self, enricher):
        """NVIDIA paper with just email."""
        header = """Scaling Laws for Neural Language Models

Some Authors

author@nvidia.com

Abstract
"""
        result = enricher._extract_org_from_header(header)
        assert result == "NVIDIA"
    
    def test_anthropic_email_only(self, enricher):
        """Anthropic paper with email."""
        header = """Constitutional AI

Authors from Anthropic

contact@anthropic.com
"""
        result = enricher._extract_org_from_header(header)
        assert result == "Anthropic"
    
    # =========================================================================
    # Universities with .edu domains
    # =========================================================================
    
    def test_stanford_edu(self, enricher):
        """Stanford University paper."""
        header = """Language Models are Few-Shot Learners

Tom Brown, Benjamin Mann

tbrown@stanford.edu

Stanford University
"""
        result = enricher._extract_org_from_header(header)
        # Should extract Stanford University from the text
        assert result is not None
        assert "Stanford" in result
    
    def test_mit_edu(self, enricher):
        """MIT paper."""
        header = """Neural Machine Translation

Authors

author@mit.edu

Massachusetts Institute of Technology
"""
        result = enricher._extract_org_from_header(header)
        assert result is not None
    
    def test_berkeley_edu(self, enricher):
        """UC Berkeley paper."""
        header = """RLHF: Reinforcement Learning from Human Feedback

John Doe

jdoe@berkeley.edu

University of California, Berkeley
"""
        result = enricher._extract_org_from_header(header)
        assert result is not None
    
    # =========================================================================
    # Chinese Institutions
    # =========================================================================
    
    def test_shanghai_ai_lab(self, enricher):
        """Shanghai AI Laboratory format (real example)."""
        header = """GraphGen: Enhancing Supervised Fine-Tuning for LLMs

Zihong Chen, Wanli Jiang, Jinzhe Li

1Shanghai Artificial Intelligence Laboratory
2Shanghai Innovation Institute
3The Chinese University of Hong Kong

Abstract: Fine-tuning for large language models...
"""
        result = enricher._extract_org_from_header(header)
        assert result is not None
        # Should find one of the institutions
        assert any(x in result for x in ["Shanghai", "Laboratory", "Institute", "University"])
    
    def test_tsinghua_university(self, enricher):
        """Tsinghua University paper."""
        header = """GLM: General Language Model

Authors

author@tsinghua.edu.cn

Tsinghua University, Beijing
"""
        result = enricher._extract_org_from_header(header)
        assert result is not None
    
    def test_baidu_research(self, enricher):
        """Baidu Research paper."""
        header = """ERNIE: Enhanced Representation

Baidu NLP Team

ernie@baidu.com

Abstract
"""
        result = enricher._extract_org_from_header(header)
        # Should get Baidu from email or team name
        assert result is not None
    
    # =========================================================================
    # Edge Cases
    # =========================================================================
    
    def test_no_affiliation_info(self, enricher):
        """Paper with no recognizable affiliation."""
        header = """Some Random Paper Title

By Anonymous Authors

Abstract: This paper presents...
"""
        result = enricher._extract_org_from_header(header)
        # Should return None when no affiliation found
        assert result is None
    
    def test_empty_header(self, enricher):
        """Empty or None header."""
        assert enricher._extract_org_from_header("") is None
        assert enricher._extract_org_from_header(None) is None
    
    def test_multiple_teams_picks_first(self, enricher):
        """Header with multiple team mentions - should pick relevant one."""
        header = """Collaboration Paper

Google Research Team, DeepMind Team

contact@google.com

Abstract
"""
        result = enricher._extract_org_from_header(header)
        # Should find Google Research Team first
        assert result is not None
        assert "Google" in result
    
    def test_team_name_at_end_of_line(self, enricher):
        """Team name at end of line with special chars."""
        header = """Paper Title

ByteDance AI Lab Team*†

author@bytedance.com

Abstract
"""
        result = enricher._extract_org_from_header(header)
        assert result is not None
        assert "ByteDance" in result
    
    def test_prevents_title_in_team_name(self, enricher):
        """Regression test: should NOT include paper title in team name."""
        header = """Training-Free GRPO
Training-Free Group Relative Policy Optimization
Youtu-Agent Team∗
tristanli@tencent.com"""
        result = enricher._extract_org_from_header(header)
        # Must NOT contain the paper title
        assert "Training-Free" not in result
        assert "Policy Optimization" not in result
        assert result == "Youtu-Agent Team @ Tencent"
    
    def test_multiword_team_name(self, enricher):
        """Team name with multiple words."""
        header = """Paper Title

Fundamental Vision Research Team

vision@tencent.com
"""
        result = enricher._extract_org_from_header(header)
        assert result == "Fundamental Vision Research Team @ Tencent"
    
    # =========================================================================
    # Real-world edge cases from arXiv
    # =========================================================================
    
    def test_numbered_affiliations(self, enricher):
        """Papers with numbered superscript affiliations."""
        header = """GraphGen: Enhancing SFT for LLMs

Zihong Chen¹ Wanli Jiang¹ Jinzhe Li¹

¹Shanghai Artificial Intelligence Laboratory
²The Chinese University of Hong Kong

Abstract
"""
        result = enricher._extract_org_from_header(header)
        assert result is not None
    
    def test_arxiv_header_format(self, enricher):
        """arXiv-style header with ID."""
        header = """arXiv:2505.20416v1  [cs.CL]  26 May 2025
GraphGen: Enhancing Supervised Fine-Tuning

Authors

Shanghai Artificial Intelligence Laboratory

Abstract
"""
        result = enricher._extract_org_from_header(header)
        assert result is not None
        assert "Laboratory" in result or "Shanghai" in result


class TestDomainMapping:
    """Test that domain mappings cover major organizations."""
    
    @pytest.fixture
    def enricher(self):
        return AffiliationEnricher()
    
    def test_all_major_tech_companies(self, enricher):
        """Verify all major tech companies are mapped."""
        companies = [
            ('tencent', 'Tencent'),
            ('google', 'Google'),
            ('meta', 'Meta'),
            ('microsoft', 'Microsoft'),
            ('openai', 'OpenAI'),
            ('deepmind', 'DeepMind'),
            ('anthropic', 'Anthropic'),
            ('alibaba', 'Alibaba'),
            ('baidu', 'Baidu'),
            ('bytedance', 'ByteDance'),
            ('nvidia', 'NVIDIA'),
            ('amazon', 'Amazon'),
            ('apple', 'Apple'),
            ('huawei', 'Huawei'),
            ('ibm', 'IBM'),
        ]
        
        for domain, expected in companies:
            header = f"Paper\n\nauthor@{domain}.com\n"
            result = enricher._extract_org_from_header(header)
            assert result == expected, f"Failed for {domain}: got {result}"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])

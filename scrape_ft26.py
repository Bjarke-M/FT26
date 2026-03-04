#!/usr/bin/env python3
"""
FT26 Kandidattest Scraper - Folketingsvalg 2026

Scrapes all candidate responses from Altinget's Kandidattest via their VAA API.
Outputs a wide-format CSV with candidate metadata and question responses.

Usage:
    mamba activate pymc
    python scrape_ft26.py
"""

import requests
import json
import pandas as pd
from datetime import datetime
import time
import sys
import os
from collections import defaultdict
from typing import Dict, List, Optional, Tuple

# ============================================================================
# API Configuration
# ============================================================================

API_BASE = 'https://api.altinget.dk/vaa-api'
API_KEY = '7f8ef1d7-ccb1-4be8-af80-4616c704a816'
ELECTION_ID = 13
VALGOMAT_ID = 15

HEADERS = {
    'Authorization': API_KEY,
    'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36'
}

REQUEST_DELAY = 0.3  # seconds between API calls

ANSWER_MAP = {
    1: 'Helt uenig',
    2: 'Overvejende uenig',
    4: 'Overvejende enig',
    5: 'Helt enig'
}

PROFILE_URL_TEMPLATE = 'https://www.altinget.dk/kandidattest/FT26/profil/{urlKey}'


# ============================================================================
# API Functions
# ============================================================================

def api_get(endpoint: str, params: dict = None) -> any:
    """Make a GET request to the VAA API."""
    if params is None:
        params = {}
    params.setdefault('electionId', ELECTION_ID)

    url = f'{API_BASE}{endpoint}'
    response = requests.get(url, params=params, headers=HEADERS, timeout=15)
    response.raise_for_status()
    return response.json()


def get_big_constituencies() -> List[dict]:
    """Get all storkredse (big constituencies)."""
    return api_get('/v1/GetBigConstituencies')


def get_small_constituencies() -> List[dict]:
    """Get all small constituencies with their storkreds mapping."""
    return api_get('/v1/GetSmallConstituencies')


def get_questions() -> List[dict]:
    """Get all questions for the election."""
    # v2 endpoint, needs valgomatId and a groupId (any valid one works)
    scs = get_small_constituencies()
    first_sc_id = scs[0]['ID']
    return api_get('/v2/GetQuestions', {
        'valgomatId': VALGOMAT_ID,
        'groupId': first_sc_id
    })


def get_ballot_list(group_id: int) -> List[dict]:
    """Get candidates for a small constituency."""
    data = api_get('/v1/GetBallotList', {'groupId': group_id})
    if isinstance(data, str):
        return []  # "Ballot candidates not found"
    return data.get('BallotCandidates', [])


def get_candidate_details(candidate_id: int) -> Optional[dict]:
    """Get detailed info for a single candidate."""
    data = api_get('/v1/GetCandidate', {'candidateId': candidate_id})
    if isinstance(data, list) and data:
        return data[0]
    return None


def get_candidate_answers(candidate_id: int) -> List[dict]:
    """Get a candidate's answers to all questions."""
    return api_get('/v1/GetCandidateAnswers', {
        'candidateId': candidate_id,
        'valgomatId': VALGOMAT_ID
    })


# ============================================================================
# Data Collection
# ============================================================================

def collect_all_candidates() -> Tuple[List[dict], dict]:
    """Collect all unique candidates across all storkredse.

    Returns (candidates_list, storkreds_mapping).
    """
    print("Fetching constituencies...")
    big_constituencies = get_big_constituencies()
    small_constituencies = get_small_constituencies()

    # Group small constituencies by big constituency
    sc_by_bc = defaultdict(list)
    for sc in small_constituencies:
        sc_by_bc[sc['ID_BigConstituency']].append(sc)

    bc_names = {bc['ID']: bc['Name'] for bc in big_constituencies}

    all_candidates = {}
    print(f"\nCollecting candidates from {len(big_constituencies)} storkredse...")
    print("-" * 70)

    for bc in big_constituencies:
        bc_scs = sc_by_bc[bc['ID']]
        # Use first small constituency to get the ballot
        first_sc = bc_scs[0]
        candidates = get_ballot_list(first_sc['ID'])

        new = 0
        for c in candidates:
            cid = c['candidateId']
            if cid not in all_candidates:
                all_candidates[cid] = c
                all_candidates[cid]['storkreds'] = bc['Name']
                all_candidates[cid]['storkreds_id'] = bc['ID']
                new += 1

        print(f"  {bc['Name']:35s}: {len(candidates):4d} candidates ({new} new)")
        time.sleep(REQUEST_DELAY)

    print("-" * 70)
    print(f"Total unique candidates: {len(all_candidates)}")

    return list(all_candidates.values()), bc_names


def scrape_candidate(candidate_id: int, questions: List[dict]) -> Optional[Dict]:
    """Scrape full data for a single candidate."""
    try:
        # Get candidate details
        details = get_candidate_details(candidate_id)
        if not details:
            return None

        result = {
            'id': details['ID'],
            'name': f"{details['Firstname']} {details['LastName']}",
            'party': details['CurrentParty'],
            'party_letter': details.get('CurrentPartyCode', ''),
            'profession': details.get('Profession', ''),
            'education': details.get('Education', ''),
            'gender': details.get('Gender', ''),
            'age': None,
            'url': PROFILE_URL_TEMPLATE.format(urlKey=details.get('UrlKey', '')),
        }

        # Calculate age
        birthdate_str = details.get('Birthdate')
        if birthdate_str:
            try:
                birthdate = datetime.fromisoformat(birthdate_str.replace('Z', '+00:00'))
                age = (datetime.now() - birthdate.replace(tzinfo=None)).days // 365
                result['age'] = age
            except (ValueError, TypeError):
                pass

        # Get answers
        time.sleep(REQUEST_DELAY)
        answers = get_candidate_answers(candidate_id)

        for answer in answers:
            q_id = answer['QuestionID']
            answer_val = answer['Answer']
            answer_text = ANSWER_MAP.get(answer_val, str(answer_val))
            result[f'q{q_id}'] = answer_text

        return result

    except Exception as e:
        print(f"    Error: {e}")
        return None


# ============================================================================
# Main
# ============================================================================

def main():
    print("=" * 70)
    print("Altinget FT26 - Folketingsvalg 2026 Kandidattest Scraper")
    print("=" * 70)

    # Step 1: Get questions
    print("\nFetching questions...")
    questions = get_questions()
    print(f"Found {len(questions)} questions")

    # Save questions mapping
    os.makedirs('data', exist_ok=True)
    questions_df = pd.DataFrame([{
        'column_name': f'q{q["Id"]}',
        'topic': q['Title'],
        'question': q['Question']
    } for q in questions])
    questions_df.to_csv('data/questions_mapping.csv', index=False, encoding='utf-8')

    # Also save human-readable version
    with open('data/questions_mapping.txt', 'w', encoding='utf-8') as f:
        f.write("FT26 FOLKETINGSVALG 2026 - QUESTION MAPPING\n")
        f.write("=" * 80 + "\n\n")
        for i, q in enumerate(questions, 1):
            f.write(f"Column: q{q['Id']}\n")
            f.write(f"Question {i} of {len(questions)}\n")
            f.write(f"Topic: {q['Title']}\n")
            f.write(f"Question: {q['Question']}\n")
            if q.get('ArgumentFor'):
                f.write(f"Argument for: {q['ArgumentFor']}\n")
            if q.get('ArgumentAgainst'):
                f.write(f"Argument against: {q['ArgumentAgainst']}\n")
            f.write("=" * 80 + "\n\n")

    print(f"Questions mapping saved to data/questions_mapping.csv")

    # Step 2: Collect all candidates
    candidates, bc_names = collect_all_candidates()

    # Step 3: Scrape each candidate
    print(f"\nScraping {len(candidates)} candidates...")
    print("=" * 70)

    # Load checkpoint if exists
    checkpoint_file = 'data/ft26_candidates_partial.csv'
    scraped_ids = set()
    all_data = []
    if os.path.exists(checkpoint_file):
        partial_df = pd.read_csv(checkpoint_file)
        all_data = partial_df.to_dict('records')
        scraped_ids = set(partial_df['id'].astype(str))
        print(f"Resuming from checkpoint: {len(scraped_ids)} candidates already scraped")

    for i, candidate in enumerate(candidates, 1):
        cid = candidate['candidateId']

        if str(cid) in scraped_ids:
            continue

        name_slug = candidate.get('urlKey', cid)
        print(f"[{i}/{len(candidates)}] {candidate.get('name', name_slug)[:50]}...", end='', flush=True)

        data = scrape_candidate(int(cid), questions)

        if data:
            data['storkreds'] = candidate.get('storkreds', '')
            data['storkreds_id'] = candidate.get('storkreds_id', '')
            all_data.append(data)
            n_answers = sum(1 for k in data if k.startswith('q'))
            print(f" ({data['party']}, {n_answers} answers)")
        else:
            print(f" FAILED")

        # Checkpoint every 50 candidates
        if len(all_data) % 50 == 0 and all_data:
            pd.DataFrame(all_data).to_csv(checkpoint_file, index=False, encoding='utf-8')

        time.sleep(REQUEST_DELAY)

    # Step 4: Create final output
    if not all_data:
        print("\nNo data was successfully scraped!")
        return

    df = pd.DataFrame(all_data)

    # Reorder columns
    metadata_cols = ['id', 'name', 'party', 'party_letter', 'storkreds', 'storkreds_id',
                     'age', 'gender', 'profession', 'education', 'url']
    question_cols = sorted(
        [col for col in df.columns if col.startswith('q')],
        key=lambda x: int(x[1:]) if x[1:].isdigit() else 999
    )
    final_cols = [c for c in metadata_cols if c in df.columns] + question_cols
    df = df[final_cols]

    # Save
    output_file = 'data/ft26_candidates.csv'
    df.to_csv(output_file, index=False, encoding='utf-8')

    # Clean up checkpoint
    if os.path.exists(checkpoint_file):
        os.remove(checkpoint_file)

    # Summary
    print("\n" + "=" * 70)
    print(f"Successfully scraped {len(df)} candidates")
    print(f"Data saved to: {output_file}")
    print(f"\nColumns: {len(df.columns)}")
    print(f"  - Metadata: {len(metadata_cols)}")
    print(f"  - Questions: {len(question_cols)}")

    print(f"\nCandidates by party:")
    print(df['party'].value_counts().to_string())

    print(f"\nCandidates by storkreds:")
    print(df['storkreds'].value_counts().to_string())

    n_answered = df[question_cols].notna().sum().sum()
    n_total = len(df) * len(question_cols)
    print(f"\nAnswer completeness: {n_answered}/{n_total} ({100*n_answered/n_total:.1f}%)")
    print("=" * 70)


if __name__ == '__main__':
    main()

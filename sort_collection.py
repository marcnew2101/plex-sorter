#!/usr/bin/env python3
"""
sort_collection.py — Plex Collection Sorter
Usage: python3 sort_collection.py "Collection Name"

Modes:
  1. Auto (by show premiere date, newest first)
  2. Auto (by most recent episode air date, newest first)
  3. Auto (by audience rating, highest first)
  4. Auto (alternating: latest episode + audience rating)
"""

import sys
import os
from dotenv import load_dotenv
from plexapi.server import PlexServer

load_dotenv(os.path.join(os.path.dirname(__file__), '.env'))

PLEX_URL   = os.environ['PLEX_URL']
PLEX_TOKEN = os.environ['PLEX_TOKEN']


def connect():
    print(f"Connecting to Plex at {PLEX_URL}...")
    try:
        plex = PlexServer(PLEX_URL, PLEX_TOKEN)
        print("Connected.\n")
        return plex
    except Exception as e:
        print(f"Error connecting to Plex: {e}")
        sys.exit(1)


def find_collection(plex, name):
    for section in plex.library.sections():
        for col in section.collections():
            if col.title.lower() == name.lower():
                return col
    print(f"Collection '{name}' not found.")
    sys.exit(1)


def get_items_with_meta(collection):
    """Fetch show-level metadata (premiere date) for all items."""
    return [
        {
            'title': item.title,
            'ratingKey': item.ratingKey,
            'date': getattr(item, 'originallyAvailableAt', None),
            '_item': item,
        }
        for item in collection.items()
    ]


def get_latest_episode_date(item):
    """Return the air date of the most recently aired episode for a show."""
    try:
        dates = [
            d for ep in item.episodes()
            if (d := getattr(ep, 'originallyAvailableAt', None)) is not None
        ]
        return max(dates) if dates else None
    except Exception:
        return None


def sort_by_premiere(items):
    """Sort by show premiere date descending. No-date shows go to the end."""
    dated   = [i for i in items if i['date'] is not None]
    undated = [i for i in items if i['date'] is None]
    dated.sort(key=lambda x: x['date'], reverse=True)
    return dated + undated


def sort_by_audience_rating(items):
    """Sort by audience rating descending. Unrated shows go to the end."""
    for item in items:
        item['audience_rating'] = getattr(item['_item'], 'audienceRating', None)

    rated   = [i for i in items if i['audience_rating'] is not None]
    unrated = [i for i in items if i['audience_rating'] is None]
    rated.sort(key=lambda x: x['audience_rating'], reverse=True)
    return rated + unrated


def sort_by_latest_episode(items):
    """Sort by most recent episode air date descending."""
    total = len(items)
    print(f"Fetching latest episode dates for {total} shows (this may take a moment)...")

    for idx, item in enumerate(items):
        latest = get_latest_episode_date(item['_item'])
        item['latest_episode_date'] = latest
        title = item['title']
        date_str = str(latest.date()) if latest else 'no date'
        print(f"  [{idx+1}/{total}] {title}  →  {date_str}")

    dated   = [i for i in items if i['latest_episode_date'] is not None]
    undated = [i for i in items if i['latest_episode_date'] is None]
    dated.sort(key=lambda x: x['latest_episode_date'], reverse=True)

    # Copy latest_episode_date into 'date' so preview_order can display it
    for i in dated + undated:
        i['date'] = i.get('latest_episode_date')

    return dated + undated


def sort_interleaved(items):
    """Interleave latest episode date and audience rating sorts.
    Latest episode takes odd slots (1, 3, 5...), audience rating takes even slots (2, 4, 6...).
    Each show appears only once — latest episode takes priority."""

    # Fetch episode dates
    total = len(items)
    print(f"Fetching latest episode dates for {total} shows (this may take a moment)...")
    for idx, item in enumerate(items):
        latest = get_latest_episode_date(item['_item'])
        item['latest_episode_date'] = latest
        item['audience_rating'] = getattr(item['_item'], 'audienceRating', None)
        date_str = str(latest.date()) if latest else 'no date'
        print(f"  [{idx+1}/{total}] {item['title']}  →  {date_str}")

    # Build latest episode list (descending)
    by_episode = sorted(
        [i for i in items if i['latest_episode_date'] is not None],
        key=lambda x: x['latest_episode_date'], reverse=True
    ) + [i for i in items if i['latest_episode_date'] is None]

    # Build audience rating list (descending), skipping shows already in episode list order
    by_rating = sorted(
        [i for i in items if i['audience_rating'] is not None],
        key=lambda x: x['audience_rating'], reverse=True
    ) + [i for i in items if i['audience_rating'] is None]

    # Interleave: episode list drives odd slots, rating list fills even slots
    # Shows already placed by episode are skipped in the rating list
    placed = set()
    result = []

    episode_queue = list(by_episode)
    rating_queue  = list(by_rating)

    # We interleave: take one from episode, one from rating, repeat
    ep_idx = 0
    rt_idx = 0
    use_episode = True

    while ep_idx < len(episode_queue) or rt_idx < len(rating_queue):
        if use_episode and ep_idx < len(episode_queue):
            item = episode_queue[ep_idx]
            ep_idx += 1
            if item['title'].lower() not in placed:
                item['_sort_source'] = 'episode'
                item['date'] = item['latest_episode_date']
                result.append(item)
                placed.add(item['title'].lower())
        elif not use_episode and rt_idx < len(rating_queue):
            item = rating_queue[rt_idx]
            rt_idx += 1
            if item['title'].lower() not in placed:
                item['_sort_source'] = 'rating'
                item['date'] = None  # will display rating in preview
                result.append(item)
                placed.add(item['title'].lower())
        elif ep_idx < len(episode_queue):
            item = episode_queue[ep_idx]
            ep_idx += 1
            if item['title'].lower() not in placed:
                item['_sort_source'] = 'episode'
                item['date'] = item['latest_episode_date']
                result.append(item)
                placed.add(item['title'].lower())
        elif rt_idx < len(rating_queue):
            item = rating_queue[rt_idx]
            rt_idx += 1
            if item['title'].lower() not in placed:
                item['_sort_source'] = 'rating'
                item['date'] = None
                result.append(item)
                placed.add(item['title'].lower())

        use_episode = not use_episode

    return result


def apply_sort(collection, sorted_items):
    print(f"\nApplying sort to '{collection.title}'...")
    collection.sortUpdate(sort='custom')

    total = len(sorted_items)
    for idx, item in enumerate(sorted_items):
        plex_item = collection.item(item['title'])
        after = collection.item(sorted_items[idx - 1]['title']) if idx > 0 else None
        collection.moveItem(plex_item, after=after)
        print(f"  [{idx+1}/{total}] {item['title']}")

    print(f"\nDone! '{collection.title}' has been sorted.")


def preview_order(sorted_items, mode):
    print("\nPreview:")
    for i, item in enumerate(sorted_items):
        if mode == '3':
            rating = item.get('audience_rating')
            detail = f"{rating}/10" if rating is not None else 'no rating'
        elif mode == '4':
            source = item.get('_sort_source', '')
            if source == 'episode':
                d = item.get('latest_episode_date')
                detail = f"ep: {d.date()}" if d else 'ep: no date'
            else:
                rating = item.get('audience_rating')
                detail = f"rating: {rating}/10" if rating is not None else 'rating: n/a'
        else:
            detail = str(item['date'].date()) if item.get('date') else 'no date'
        print(f"  {i+1:>3}. {item['title']}  ({detail})")


def main():
    if len(sys.argv) < 2:
        print("Usage: python3 sort_collection.py \"Collection Name\"")
        sys.exit(1)

    collection_name = sys.argv[1]

    plex       = connect()
    collection = find_collection(plex, collection_name)
    items      = get_items_with_meta(collection)

    print(f"Found '{collection.title}' with {len(items)} items.\n")
    print("Sort mode:")
    print("  1. Auto (by show premiere date, newest first)")
    print("  2. Auto (by most recent episode air date, newest first)")
    print("  3. Auto (by audience rating, highest first)")
    print("  4. Auto (interleaved: latest episode + audience rating, alternating)")
    choice = input("\nEnter 1, 2, 3, or 4: ").strip()

    if choice == '1':
        sorted_items = sort_by_premiere(items)
    elif choice == '2':
        sorted_items = sort_by_latest_episode(items)
    elif choice == '3':
        sorted_items = sort_by_audience_rating(items)
    elif choice == '4':
        sorted_items = sort_interleaved(items)
    else:
        print("Invalid choice.")
        sys.exit(1)

    preview_order(sorted_items, choice)

    confirm = input("\nApply this order to Plex? (y/n): ").strip().lower()
    if confirm == 'y':
        apply_sort(collection, sorted_items)
    else:
        print("Aborted — no changes made.")


if __name__ == '__main__':
    main()
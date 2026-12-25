'use client';

import { useState, useEffect, useRef } from 'react';

function getApiUrl() {
  if (typeof window !== 'undefined') {
    return process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';
  }
  return 'http://localhost:8000';
}

export interface Artist {
  id: string;
  name: string;
  image_url: string | null;
  note?: string; // tells apart artists with the same name
}

interface ArtistSelectorProps {
  id: string;
  placeholder?: string;
  defaultValue?: string;
  selectedArtist?: Artist | null;
  onSelect: (artist: Artist) => void;
  onType?: (text: string) => void; // typed something that isn't the chosen artist
}

export default function ArtistSelector({
  id,
  placeholder = 'Search for an artist...',
  defaultValue,
  selectedArtist: selectedArtistProp,
  onSelect,
  onType,
}: ArtistSelectorProps) {
  const [query, setQuery] = useState(defaultValue || '');
  const [artists, setArtists] = useState<Artist[]>([]);
  const [isSearching, setIsSearching] = useState(false);
  const [searchMessage, setSearchMessage] = useState('');
  const [showDropdown, setShowDropdown] = useState(false);
  const [selectedArtist, setSelectedArtist] = useState<Artist | null>(selectedArtistProp || null);
  const [focusedIndex, setFocusedIndex] = useState(-1);
  const dropdownRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    // Close dropdown when clicking outside
    const handleClickOutside = (event: MouseEvent) => {
      const target = event.target as Node;
      if (
        dropdownRef.current &&
        !dropdownRef.current.contains(target) &&
        inputRef.current &&
        !inputRef.current.contains(target)
      ) {
        setShowDropdown(false);
      }
    };

    // Use click instead of mousedown to allow dropdown items to be clicked
    document.addEventListener('click', handleClickOutside);
    return () => document.removeEventListener('click', handleClickOutside);
  }, []);

  // Sync selectedArtist from prop
  useEffect(() => {
    if (selectedArtistProp) {
      setSelectedArtist(selectedArtistProp);
      setQuery(selectedArtistProp.name);
    } else if (selectedArtistProp === null) {
      // Explicitly clear if prop is null
      setSelectedArtist(null);
      if (!defaultValue) {
        setQuery('');
      }
    }
  }, [selectedArtistProp, defaultValue]);

  useEffect(() => {
    // Debounce search
    setSearchMessage('');
    if (!query.trim()) {
      setArtists([]);
      setShowDropdown(false);
      setFocusedIndex(-1);
      return;
    }

    // Don't search if query matches selected artist name exactly
    if (selectedArtist && query.trim() === selectedArtist.name) {
      setShowDropdown(false);
      return;
    }

    let stale = false; // a newer search has started, so ignore this one
    const timeoutId = setTimeout(async () => {
      setIsSearching(true);
      try {
        const apiUrl = getApiUrl();
        const response = await fetch(`${apiUrl}/api/search?q=${encodeURIComponent(query)}&limit=8`);
        if (!response.ok) throw new Error(`Search failed (${response.status})`);
        const data = await response.json();
        if (stale) return;
        setArtists(data);
        // Only show dropdown if we have results
        if (data && data.length > 0) {
          setShowDropdown(true);
          setFocusedIndex(-1); // Reset focus when new results come in
        } else {
          setShowDropdown(false);
          setFocusedIndex(-1);
          setSearchMessage('No artists found.');
        }
      } catch (error) {
        if (stale) return;
        console.error('Search error:', error);
        setArtists([]);
        setShowDropdown(false);
        setSearchMessage("Search isn't working right now. Please try again in a minute.");
      } finally {
        if (!stale) setIsSearching(false);
      }
    }, 120); // wait for a short pause in typing

    return () => {
      stale = true;
      clearTimeout(timeoutId);
      setIsSearching(false);
    };
  }, [query, selectedArtist]);

  const handleSelect = (artist: Artist) => {
    setSelectedArtist(artist);
    setQuery(artist.name);
    setShowDropdown(false);
    setFocusedIndex(-1);
    onSelect(artist);
  };

  return (
    <div className="artist-selector">
      <div className="artist-field">
      {selectedArtist?.image_url && <img src={selectedArtist.image_url} alt="" className="chosen-photo" />}
      <input
        ref={inputRef}
        type="text"
        id={id}
        value={query}
        onChange={(e) => {
          const newValue = e.target.value;
          setQuery(newValue);
          // Clear selection if user is typing something different
          if (selectedArtist && newValue !== selectedArtist.name) {
            setSelectedArtist(null);
          }
          onType?.(newValue);
        }}
        onFocus={() => {
          // Show dropdown if we have artists and input is focused
          if (artists.length > 0) {
            setShowDropdown(true);
          }
        }}
        onKeyDown={(e) => {
          if (!showDropdown || artists.length === 0) {
            if (e.key === 'ArrowDown' && artists.length > 0) {
              e.preventDefault();
              setShowDropdown(true);
              setFocusedIndex(0);
            }
            return;
          }

          if (e.key === 'ArrowDown') {
            e.preventDefault();
            setFocusedIndex((prev) => {
              const next = prev < artists.length - 1 ? prev + 1 : 0;
              // Scroll into view
              const item = dropdownRef.current?.children[next] as HTMLElement;
              item?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
              return next;
            });
          } else if (e.key === 'ArrowUp') {
            e.preventDefault();
            setFocusedIndex((prev) => {
              const next = prev > 0 ? prev - 1 : artists.length - 1;
              // Scroll into view
              const item = dropdownRef.current?.children[next] as HTMLElement;
              item?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
              return next;
            });
          } else if (e.key === 'Enter') {
            e.preventDefault();
            if (focusedIndex >= 0 && focusedIndex < artists.length) {
              handleSelect(artists[focusedIndex]);
            } else if (artists.length > 0) {
              handleSelect(artists[0]);
            }
          } else if (e.key === 'Escape') {
            e.preventDefault();
            setShowDropdown(false);
            setFocusedIndex(-1);
            inputRef.current?.blur();
          }
        }}
        placeholder={placeholder}
        className={`artist-input${selectedArtist?.image_url ? ' has-photo' : ''}`}
        autoComplete="off"
        aria-expanded={showDropdown}
        aria-haspopup="listbox"
      />
      </div>

      {isSearching && <span className="search-indicator">Searching...</span>}
      {!isSearching && searchMessage && (
        <span className="search-indicator" role="status">{searchMessage}</span>
      )}

      {showDropdown && artists.length > 0 && (
        <div ref={dropdownRef} className="dropdown" role="listbox">
          {artists.map((artist, index) => (
            <div
              key={artist.id}
              className={`dropdown-item ${focusedIndex === index ? 'focused' : ''}`}
              onClick={(e) => {
                e.stopPropagation(); // Prevent click outside handler from firing
                handleSelect(artist);
              }}
              onMouseEnter={() => setFocusedIndex(index)}
              onMouseDown={(e) => {
                e.preventDefault(); // Prevent input blur
              }}
              onKeyDown={(e) => {
                if (e.key === 'Enter' || e.key === ' ') {
                  e.preventDefault();
                  handleSelect(artist);
                }
              }}
              tabIndex={-1}
              role="option"
              aria-selected={focusedIndex === index || selectedArtist?.id === artist.id}
            >
              {artist.image_url && (
                <img
                  src={artist.image_url}
                  alt={artist.name}
                  className="artist-image"
                />
              )}
              <span className="artist-name">
                {artist.name}
                {artist.note && <span className="artist-note"> {artist.note}</span>}
              </span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}


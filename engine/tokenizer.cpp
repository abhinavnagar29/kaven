// Text to tokens, exactly as Qwen was trained: cut the text into words by fixed rules, write each word as
// bytes, then keep joining the pair of neighbours that was learned first until no known pair is left (BPE).
#include <algorithm>
#include <climits>

#include "model.h"
#include "unicode.h"

template <size_t N> static bool in(const std::pair<uint32_t, uint32_t> (&ranges)[N], uint32_t c) {
    auto it = std::upper_bound(std::begin(ranges), std::end(ranges), c, [](uint32_t v, auto &r) { return v < r.first; });
    return it != std::begin(ranges) && c <= (it - 1)->second;
}
static bool letter(uint32_t c) { return c < 128 ? (c | 32) >= 'a' && (c | 32) <= 'z' : in(LETTERS, c); }
static bool numeral(uint32_t c) { return c < 128 ? c >= '0' && c <= '9' : in(NUMBERS, c); }
static bool space(uint32_t c) {
    return (c >= 9 && c <= 13) || c == 32 || c == 0x85 || c == 0xa0 || c == 0x1680 || (c >= 0x2000 && c <= 0x200a) || c == 0x2028 || c == 0x2029 || c == 0x202f || c == 0x205f || c == 0x3000;
}

// GPT-2's trick: each byte is shown as a printable character, so that a token never contains a raw space or newline.
static const std::vector<std::string> &byte_names() {
    static const std::vector<std::string> names = [] {
        std::vector<std::string> out(256);
        for (int b = 0, extra = 0; b < 256; b++) {
            const bool plain = (b >= 33 && b <= 126) || (b >= 161 && b <= 172) || b >= 174;
            const int c = plain ? b : 256 + extra++;
            out[b] = c < 128 ? std::string(1, (char)c) : std::string{(char)(0xc0 | c >> 6), (char)(0x80 | (c & 63))};
        }
        return out;
    }();
    return names;
}

int Tokenizer::find(const std::string &piece) const {
    auto it = ids_.find(piece);
    return it == ids_.end() ? -1 : it->second;
}

std::string Tokenizer::decode(int token) const {
    if (token < 0 || token >= size()) return "";
    const std::string &piece = pieces_[token];
    if (kinds_[token] == 3 || kinds_[token] == 4) return piece;
    static const std::unordered_map<std::string, char> back = [] {
        std::unordered_map<std::string, char> m;
        for (int b = 0; b < 256; b++) m[byte_names()[b]] = (char)b;
        return m;
    }();
    std::string out;
    for (size_t i = 0; i < piece.size();) {
        const size_t n = (unsigned char)piece[i] < 0x80 ? 1 : 2;
        auto it = back.find(piece.substr(i, n));
        if (it != back.end()) out += it->second;
        i += n;
    }
    return out;
}

void Tokenizer::merge(const std::string &word, std::vector<int> &out) const {
    std::vector<int> ids;
    for (unsigned char b : word) ids.push_back(find(byte_names()[b]));
    while (ids.size() > 1) {
        int best = INT_MAX;
        size_t at = 0;
        for (size_t i = 0; i + 1 < ids.size(); i++) {
            auto it = ranks_.find((uint64_t)ids[i] << 32 | (uint32_t)ids[i + 1]);
            if (it != ranks_.end() && it->second < best) { best = it->second; at = i; }
        }
        if (best == INT_MAX) break;
        ids[at] = merged_.at((uint64_t)ids[at] << 32 | (uint32_t)ids[at + 1]);
        ids.erase(ids.begin() + at + 1);
    }
    out.insert(out.end(), ids.begin(), ids.end());
}

// The training rules, as one regular expression, alternatives tried in this order:
//   's 't 're 've 'm 'll 'd | [^\r\n letter number]? letters+ | number | ' '? other+ [\r\n]* | space* [\r\n]+ | space+ (not before text) | space+
void Tokenizer::split_words(std::string_view text, std::vector<int> &out) const {
    std::vector<uint32_t> c;
    std::vector<size_t> at;
    for (size_t i = 0; i < text.size();) {
        const unsigned char b = text[i];
        size_t n = b < 0x80 ? 1 : b >= 0xf0 && b < 0xf8 ? 4 : b >= 0xe0 ? 3 : b >= 0xc0 ? 2 : 1;
        uint32_t v = n == 1 ? b : b & (0xff >> (n + 1));
        if (b >= 0xf8 || (b >= 0x80 && b < 0xc0) || i + n > text.size()) { n = 1; v = 0xfffd; }
        else for (size_t j = 1; j < n; j++) {
            if ((text[i + j] & 0xc0) != 0x80) { n = 1; v = 0xfffd; break; }
            v = v << 6 | (text[i + j] & 0x3f);
        }
        c.push_back(v);
        at.push_back(i);
        i += n;
    }
    at.push_back(text.size());
    const size_t n = c.size();
    auto line = [&](size_t i) { return c[i] == '\r' || c[i] == '\n'; };
    auto other = [&](size_t i) { return !space(c[i]) && !letter(c[i]) && !numeral(c[i]); };
    for (size_t i = 0; i < n;) {
        size_t end = i;
        if (c[i] == '\'' && i + 1 < n) {
            const uint32_t a = c[i + 1] | 32, b = i + 2 < n ? c[i + 2] | 32 : 0;
            if ((a == 'r' && b == 'e') || (a == 'v' && b == 'e') || (a == 'l' && b == 'l')) end = i + 3;
            else if (a == 's' || a == 't' || a == 'm' || a == 'd') end = i + 2;
        }
        if (end == i) {
            size_t j = i;
            if (!line(i) && !letter(c[i]) && !numeral(c[i]) && i + 1 < n && letter(c[i + 1])) j++;
            if (letter(c[j])) { while (j < n && letter(c[j])) j++; end = j; }
        }
        if (end == i && numeral(c[i])) end = i + 1;
        if (end == i) {
            size_t j = i + (c[i] == ' ' && i + 1 < n && other(i + 1));
            if (other(j)) { while (j < n && other(j)) j++; while (j < n && line(j)) j++; end = j; }
        }
        if (end == i) {
            size_t j = i, last_line = 0;
            while (j < n && space(c[j])) { if (line(j)) last_line = j + 1; j++; }
            end = last_line ? last_line : j < n && j - i > 1 ? j - 1 : j;  // leave one space for the word that follows
        }
        merge(std::string(text.substr(at[i], at[end] - at[i])), out);
        i = end;
    }
}

std::vector<int> Tokenizer::encode(std::string_view text, bool special) const {
    std::vector<int> out;
    while (!text.empty()) {
        size_t first = std::string_view::npos;
        const std::pair<std::string, int> *found = nullptr;
        if (special)
            for (auto &s : special_) {
                const size_t p = text.find(s.first);
                if (p < first) { first = p; found = &s; }
            }
        split_words(text.substr(0, first), out);
        if (!found) break;
        out.push_back(found->second);
        text.remove_prefix(first + found->first.size());
    }
    return out;
}

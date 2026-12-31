// The inner loops. Nearly all of the time goes into dot_q4 and dot_q6, so these two are written by hand for AVX2.
//
// How the weights are stored. A block is 256 weights.
//   Q4_K, 144 bytes: 8 groups of 32 weights. weight = d * scale[group] * q  -  dmin * min[group],  q in 0..15
//   Q6_K, 210 bytes: 16 groups of 16 weights. weight = d * scale[group] * (q - 32),                q in 0..63
// The vector is first rounded to 8 bits (BlockQ8). Then a dot product is whole-number arithmetic, 32 at a time,
// with only two floating-point multiplications for each block of 256.
#include <immintrin.h>

#include <cmath>
#include <cstring>

#include "model.h"

#pragma pack(push, 1)
struct BlockQ4 { uint16_t d, dmin; uint8_t scales[12], q[128]; };
struct BlockQ6 { uint8_t low[128], high[64]; int8_t scales[16]; uint16_t d; };
#pragma pack(pop)
static_assert(sizeof(BlockQ4) == 144 && sizeof(BlockQ6) == 210);

static inline float half(uint16_t h) { return _cvtsh_ss(h); }

static inline float sum(__m256 v) {
    __m128 a = _mm_add_ps(_mm256_castps256_ps128(v), _mm256_extractf128_ps(v, 1));
    a = _mm_add_ps(a, _mm_movehl_ps(a, a));
    return _mm_cvtss_f32(_mm_add_ss(a, _mm_movehdup_ps(a)));
}

// 8 scales and 8 minimums of 6 bits each are packed into 12 bytes.
static inline void unpack_q4_scales(const uint8_t *packed, uint8_t scales[8], uint8_t mins[8]) {
    for (int i = 0; i < 4; i++) {
        scales[i] = packed[i] & 63;
        mins[i] = packed[4 + i] & 63;
        scales[4 + i] = (packed[8 + i] & 15) | ((packed[i] >> 6) << 4);
        mins[4 + i] = (packed[8 + i] >> 4) | ((packed[4 + i] >> 6) << 4);
    }
}

void to_q8(const float *x, BlockQ8 *out, int64_t n) {
    for (int64_t b = 0; b < n / 256; b++, x += 256, out++) {
        __m256 most = _mm256_setzero_ps();
        const __m256 no_sign = _mm256_castsi256_ps(_mm256_set1_epi32(0x7fffffff));
        for (int i = 0; i < 256; i += 8) most = _mm256_max_ps(most, _mm256_and_ps(no_sign, _mm256_loadu_ps(x + i)));
        alignas(32) float m[8];
        _mm256_store_ps(m, most);
        float largest = 0;
        for (float v : m) largest = std::fmax(largest, v);
        out->scale = largest / 127;
        const __m256 inverse = _mm256_set1_ps(largest > 0 ? 127 / largest : 0);
        for (int i = 0; i < 256; i += 32) {
            __m256i v[4];
            for (int j = 0; j < 4; j++) v[j] = _mm256_cvtps_epi32(_mm256_mul_ps(inverse, _mm256_loadu_ps(x + i + 8 * j)));
            __m256i bytes = _mm256_packs_epi16(_mm256_packs_epi32(v[0], v[1]), _mm256_packs_epi32(v[2], v[3]));
            _mm256_storeu_si256((__m256i *)(out->q + i), _mm256_permutevar8x32_epi32(bytes, _mm256_setr_epi32(0, 4, 1, 5, 2, 6, 3, 7)));
        }
        for (int g = 0; g < 16; g++) {
            int s = 0;
            for (int i = 0; i < 16; i++) s += out->q[16 * g + i];
            out->sums[g] = (int16_t)s;
        }
    }
}

float dot_q4_plain(const uint8_t *row, const BlockQ8 *y, int64_t n) {
    float total = 0;
    const auto *x = (const BlockQ4 *)row;
    for (int64_t b = 0; b < n / 256; b++, x++, y++) {
        uint8_t scales[8], mins[8];
        unpack_q4_scales(x->scales, scales, mins);
        int products = 0, minimums = 0;
        for (int i = 0; i < 256; i++) {
            int byte = x->q[i / 64 * 32 + i % 32], q = i % 64 < 32 ? byte & 15 : byte >> 4;
            products += scales[i / 32] * q * y->q[i];
            minimums += mins[i / 32] * y->q[i];
        }
        total += y->scale * (half(x->d) * products - half(x->dmin) * minimums);
    }
    return total;
}

float dot_q4(const uint8_t *row, const BlockQ8 *y, int64_t n) {
    const auto *x = (const BlockQ4 *)row;
    const __m256i nibble = _mm256_set1_epi8(15);
    __m256 total = _mm256_setzero_ps();
    float minimums = 0;
    for (int64_t b = 0; b < n / 256; b++, x++, y++) {
        uint8_t scales[8], mins[8];
        unpack_q4_scales(x->scales, scales, mins);
        // the minimum is the same for 32 weights, so only the sum of the 32 inputs matters
        const __m256i sums = _mm256_loadu_si256((const __m256i *)y->sums);
        const __m128i pairs = _mm_hadd_epi16(_mm256_castsi256_si128(sums), _mm256_extracti128_si256(sums, 1));
        __m128i m = _mm_madd_epi16(_mm_cvtepu8_epi16(_mm_loadl_epi64((const __m128i *)mins)), pairs);
        m = _mm_add_epi32(m, _mm_shuffle_epi32(m, 0x4e));
        minimums += y->scale * half(x->dmin) * (_mm_cvtsi128_si32(m) + _mm_extract_epi32(m, 1));

        __m256i products = _mm256_setzero_si256();
        for (int g = 0; g < 4; g++) {
            const __m256i bytes = _mm256_loadu_si256((const __m256i *)(x->q + 32 * g));
            const __m256i low = _mm256_and_si256(bytes, nibble), high = _mm256_and_si256(_mm256_srli_epi16(bytes, 4), nibble);
            const __m256i a = _mm256_maddubs_epi16(low, _mm256_loadu_si256((const __m256i *)(y->q + 64 * g)));
            const __m256i c = _mm256_maddubs_epi16(high, _mm256_loadu_si256((const __m256i *)(y->q + 64 * g + 32)));
            products = _mm256_add_epi32(products, _mm256_madd_epi16(_mm256_set1_epi16(scales[2 * g]), a));
            products = _mm256_add_epi32(products, _mm256_madd_epi16(_mm256_set1_epi16(scales[2 * g + 1]), c));
        }
        total = _mm256_fmadd_ps(_mm256_set1_ps(y->scale * half(x->d)), _mm256_cvtepi32_ps(products), total);
    }
    return sum(total) - minimums;
}

static inline int q6_value(const BlockQ6 *x, int i) {
    int part = i / 128, k = i % 128, column = k % 32, quarter = k / 32;
    int low = x->low[64 * part + column + (quarter & 1) * 32], high = x->high[32 * part + column];
    return ((quarter < 2 ? low & 15 : low >> 4) | ((high >> (2 * quarter)) & 3) << 4) - 32;
}

float dot_q6_plain(const uint8_t *row, const BlockQ8 *y, int64_t n) {
    float total = 0;
    const auto *x = (const BlockQ6 *)row;
    for (int64_t b = 0; b < n / 256; b++, x++, y++) {
        int products = 0;
        for (int i = 0; i < 256; i++) products += x->scales[i / 16] * q6_value(x, i) * y->q[i];
        total += y->scale * half(x->d) * products;
    }
    return total;
}

float dot_q6(const uint8_t *row, const BlockQ8 *y, int64_t n) {
    const auto *x = (const BlockQ6 *)row;
    const __m256i nibble = _mm256_set1_epi8(15), top = _mm256_set1_epi8(0x30);
    __m256 total = _mm256_setzero_ps();
    for (int64_t b = 0; b < n / 256; b++, x++, y++) {
        const __m256i scales = _mm256_cvtepi8_epi16(_mm_loadu_si128((const __m128i *)x->scales));
        // sum(scale * (q - 32) * y) = sum(scale * q * y) - 32 * sum(scale * sum of y), so q can stay unsigned
        __m256i products = _mm256_sub_epi32(_mm256_setzero_si256(), _mm256_slli_epi32(_mm256_madd_epi16(scales, _mm256_loadu_si256((const __m256i *)y->sums)), 5));
        for (int part = 0; part < 2; part++) {
            const __m256i a = _mm256_loadu_si256((const __m256i *)(x->low + 64 * part)), c = _mm256_loadu_si256((const __m256i *)(x->low + 64 * part + 32));
            const __m256i h = _mm256_loadu_si256((const __m256i *)(x->high + 32 * part));
            const __m256i q[4] = {
                _mm256_or_si256(_mm256_and_si256(a, nibble), _mm256_and_si256(_mm256_slli_epi16(h, 4), top)),
                _mm256_or_si256(_mm256_and_si256(c, nibble), _mm256_and_si256(_mm256_slli_epi16(h, 2), top)),
                _mm256_or_si256(_mm256_and_si256(_mm256_srli_epi16(a, 4), nibble), _mm256_and_si256(h, top)),
                _mm256_or_si256(_mm256_and_si256(_mm256_srli_epi16(c, 4), nibble), _mm256_and_si256(_mm256_srli_epi16(h, 2), top))};
            for (int g = 0; g < 4; g++) {
                const __m256i pairs = _mm256_maddubs_epi16(q[g], _mm256_loadu_si256((const __m256i *)(y->q + 128 * part + 32 * g)));
                const int8_t *s = x->scales + 8 * part + 2 * g;  // one scale for each half of the 32
                products = _mm256_add_epi32(products, _mm256_madd_epi16(_mm256_set_m128i(_mm_set1_epi16(s[1]), _mm_set1_epi16(s[0])), pairs));
            }
        }
        total = _mm256_fmadd_ps(_mm256_set1_ps(y->scale * half(x->d)), _mm256_cvtepi32_ps(products), total);
    }
    return sum(total);
}

void unpack_row(const Tensor &t, int64_t row, float *out) {
    const uint8_t *data = t.row(row);
    if (t.type == F32) { std::memcpy(out, data, t.cols * 4); return; }
    for (int64_t b = 0; b < t.cols / 256; b++, out += 256) {
        if (t.type == Q6_K) {
            const auto *x = (const BlockQ6 *)data + b;
            for (int i = 0; i < 256; i++) out[i] = half(x->d) * x->scales[i / 16] * q6_value(x, i);
        } else {
            const auto *x = (const BlockQ4 *)data + b;
            uint8_t scales[8], mins[8];
            unpack_q4_scales(x->scales, scales, mins);
            for (int i = 0; i < 256; i++) {
                int byte = x->q[i / 64 * 32 + i % 32], q = i % 64 < 32 ? byte & 15 : byte >> 4;
                out[i] = half(x->d) * scales[i / 32] * q - half(x->dmin) * mins[i / 32];
            }
        }
    }
}

float dot_half(const float *a, const uint16_t *b, int n) {
    __m256 s0 = _mm256_setzero_ps(), s1 = _mm256_setzero_ps();
    for (int i = 0; i < n; i += 16) {
        s0 = _mm256_fmadd_ps(_mm256_loadu_ps(a + i), _mm256_cvtph_ps(_mm_loadu_si128((const __m128i *)(b + i))), s0);
        s1 = _mm256_fmadd_ps(_mm256_loadu_ps(a + i + 8), _mm256_cvtph_ps(_mm_loadu_si128((const __m128i *)(b + i + 8))), s1);
    }
    return sum(_mm256_add_ps(s0, s1));
}

void add_scaled_half(float *out, const uint16_t *x, float by, int n) {
    const __m256 k = _mm256_set1_ps(by);
    for (int i = 0; i < n; i += 8)
        _mm256_storeu_ps(out + i, _mm256_fmadd_ps(k, _mm256_cvtph_ps(_mm_loadu_si128((const __m128i *)(x + i))), _mm256_loadu_ps(out + i)));
}

void to_half(const float *x, uint16_t *out, int n) {
    for (int i = 0; i < n; i += 8) _mm_storeu_si128((__m128i *)(out + i), _mm256_cvtps_ph(_mm256_loadu_ps(x + i), 0));
}

void rms_norm(float *x, const float *weight, int n, float eps) {
    double squares = 0;
    for (int i = 0; i < n; i++) squares += (double)x[i] * x[i];
    const float by = 1 / std::sqrt((float)(squares / n) + eps);
    for (int i = 0; i < n; i++) x[i] *= by * weight[i];
}

// e^x for 8 numbers: 2^k times a polynomial for the rest. Good to about 7 digits, which is all a float has.
static inline __m256 exp8(__m256 x) {
    x = _mm256_max_ps(_mm256_min_ps(x, _mm256_set1_ps(88)), _mm256_set1_ps(-87));
    const __m256 k = _mm256_round_ps(_mm256_mul_ps(x, _mm256_set1_ps(1.44269504f)), _MM_FROUND_TO_NEAREST_INT | _MM_FROUND_NO_EXC);
    __m256 r = _mm256_fnmadd_ps(k, _mm256_set1_ps(0.693359375f), x);
    r = _mm256_fnmadd_ps(k, _mm256_set1_ps(-2.12194440e-4f), r);
    __m256 p = _mm256_set1_ps(1.9875691500e-4f);
    for (float c : {1.3981999507e-3f, 8.3334519073e-3f, 4.1665795894e-2f, 1.6666665459e-1f, 5.0000001201e-1f, 1.0f, 1.0f}) p = _mm256_fmadd_ps(p, r, _mm256_set1_ps(c));
    return _mm256_mul_ps(p, _mm256_castsi256_ps(_mm256_slli_epi32(_mm256_add_epi32(_mm256_cvtps_epi32(k), _mm256_set1_epi32(127)), 23)));
}

void softmax(float *x, int n) {
    float largest = x[0], total = 0;
    for (int i = 1; i < n; i++) largest = std::fmax(largest, x[i]);
    int i = 0;
    __m256 sums = _mm256_setzero_ps();
    for (; i + 8 <= n; i += 8) {
        const __m256 e = exp8(_mm256_sub_ps(_mm256_loadu_ps(x + i), _mm256_set1_ps(largest)));
        _mm256_storeu_ps(x + i, e);
        sums = _mm256_add_ps(sums, e);
    }
    for (; i < n; i++) total += x[i] = std::exp(x[i] - largest);
    total = 1 / (total + sum(sums));
    for (i = 0; i < n; i++) x[i] *= total;
}

void silu_times(float *x, const float *by, int n) {  // x = x * sigmoid(x) * by
    int i = 0;
    for (; i + 8 <= n; i += 8) {
        const __m256 v = _mm256_loadu_ps(x + i), one = _mm256_set1_ps(1);
        const __m256 s = _mm256_div_ps(v, _mm256_add_ps(one, exp8(_mm256_sub_ps(_mm256_setzero_ps(), v))));
        _mm256_storeu_ps(x + i, _mm256_mul_ps(s, _mm256_loadu_ps(by + i)));
    }
    for (; i < n; i++) x[i] = x[i] / (1 + std::exp(-x[i])) * by[i];
}

#include "model.h"

#include <fcntl.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cmath>
#include <condition_variable>
#include <cstring>
#include <mutex>
#include <stdexcept>
#include <thread>

static double now() { return std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count(); }

size_t Tensor::row_bytes() const { return type == F32 ? cols * 4 : cols / 256 * (type == Q4_K ? 144 : 210); }

// ---------- threads ----------

struct Threads::State {
    std::vector<std::thread> workers;
    const std::function<void(int)> *job = nullptr;
    std::atomic<uint64_t> round{0};
    std::atomic<int> left{0};
    std::atomic<bool> quit{false};
    std::mutex lock;
    std::condition_variable wake;
};

Threads::Threads(int n) : s_(std::make_unique<State>()), n_(std::max(1, n)) {
    for (int id = 1; id < n_; id++)
        s_->workers.emplace_back([this, id] {
            for (uint64_t seen = 0;;) {
                // Watch for the next job for a moment, because it usually comes within microseconds; then sleep.
                for (int spin = 0; spin < 20000 && s_->round.load(std::memory_order_acquire) == seen; spin++) __builtin_ia32_pause();
                if (s_->round.load(std::memory_order_acquire) == seen) {
                    std::unique_lock<std::mutex> hold(s_->lock);
                    s_->wake.wait(hold, [&] { return s_->round.load(std::memory_order_acquire) != seen; });
                }
                seen++;
                if (s_->quit) return;
                (*s_->job)(id);
                s_->left.fetch_sub(1, std::memory_order_acq_rel);
            }
        });
}

Threads::~Threads() {
    s_->quit = true;
    { std::lock_guard<std::mutex> hold(s_->lock); s_->round++; }
    s_->wake.notify_all();
    for (auto &w : s_->workers) w.join();
}

void Threads::run(const std::function<void(int)> &job) {
    s_->job = &job;
    s_->left.store(n_ - 1, std::memory_order_release);
    { std::lock_guard<std::mutex> hold(s_->lock); s_->round.fetch_add(1, std::memory_order_acq_rel); }
    s_->wake.notify_all();
    job(0);
    while (s_->left.load(std::memory_order_acquire)) __builtin_ia32_pause();
}

void Threads::split(int64_t total, const std::function<void(int64_t, int64_t)> &job, int64_t grain) {
    if (total <= grain) { job(0, total); return; }
    std::atomic<int64_t> next{0};
    run([&](int) { for (int64_t at; (at = next.fetch_add(grain)) < total;) job(at, std::min(total, at + grain)); });
}

// ---------- the file ----------

namespace {
struct Reader {  // every length in the file is checked, because the file may be damaged
    const uint8_t *at, *end;
    void need(uint64_t n) const { if (n > (uint64_t)(end - at)) throw std::runtime_error("the model file is cut short"); }
    template <class T> T get() { need(sizeof(T)); T v; std::memcpy(&v, at, sizeof(T)); at += sizeof(T); return v; }
    std::string text() { auto n = get<uint64_t>(); need(n); std::string s((const char *)at, n); at += n; return s; }
};
const int WIDTH[] = {1, 1, 2, 2, 4, 4, 4, 1, 0, 0, 8, 8, 8};
double number(Reader &r, uint32_t type) {
    switch (type) {
        case 0: case 7: return r.get<uint8_t>();
        case 1: return r.get<int8_t>();
        case 2: return r.get<uint16_t>();
        case 3: return r.get<int16_t>();
        case 4: return r.get<uint32_t>();
        case 5: return r.get<int32_t>();
        case 6: return r.get<float>();
        case 10: return (double)r.get<uint64_t>();
        case 11: return (double)r.get<int64_t>();
        case 12: return r.get<double>();
    }
    throw std::runtime_error("unknown value type in the model file");
}
}  // namespace

void Model::parse() {
    Reader r{file_, file_ + size_};
    if (size_ < 4 || std::memcmp(file_, "GGUF", 4)) throw std::runtime_error("this is not a GGUF file");
    r.at += 4;
    if (auto version = r.get<uint32_t>(); version < 2 || version > 3) throw std::runtime_error("unknown GGUF version");
    const auto n_tensors = r.get<uint64_t>(), n_values = r.get<uint64_t>();
    std::unordered_map<std::string, double> numbers;
    std::unordered_map<std::string, std::string> texts;
    std::vector<std::string> merges;
    for (uint64_t i = 0; i < n_values; i++) {
        const std::string key = r.text();
        const auto type = r.get<uint32_t>();
        if (type == 8) texts[key] = r.text();
        else if (type != 9) numbers[key] = number(r, type);
        else {
            const auto item = r.get<uint32_t>();
            const auto n = r.get<uint64_t>();
            if (item == 8) {
                std::vector<std::string> list;
                for (uint64_t j = 0; j < n; j++) list.push_back(r.text());
                if (key == "tokenizer.ggml.tokens") tokenizer.pieces_ = std::move(list);
                else if (key == "tokenizer.ggml.merges") merges = std::move(list);
            } else if (key == "tokenizer.ggml.token_type") for (uint64_t j = 0; j < n; j++) tokenizer.kinds_.push_back((int)number(r, item));
            else {
                if (item > 12 || !WIDTH[item]) throw std::runtime_error("unknown list type in the model file");
                r.need(n > (uint64_t)(r.end - r.at) ? ~0ull : n * WIDTH[item]);
                r.at += n * WIDTH[item];
            }
        }
    }
    if (texts["general.architecture"] != "qwen3") throw std::runtime_error("this engine runs Qwen3 models, not " + texts["general.architecture"]);
    name = texts["general.name"];
    auto value = [&](const std::string &key) {
        if (!numbers.count(key)) throw std::runtime_error("the model file does not say " + key);
        return numbers[key];
    };
    dim_ = (int)value("qwen3.embedding_length");
    layers_ = (int)value("qwen3.block_count");
    heads_ = (int)value("qwen3.attention.head_count");
    kv_heads_ = (int)value("qwen3.attention.head_count_kv");
    head_dim_ = (int)value("qwen3.attention.key_length");
    hidden_ = (int)value("qwen3.feed_forward_length");
    eps_ = (float)value("qwen3.attention.layer_norm_rms_epsilon");
    rope_base_ = (float)value("qwen3.rope.freq_base");
    end_token = (int)value("tokenizer.ggml.eos_token_id");
    vocab_ = tokenizer.size();

    struct Entry { std::string name; Tensor t; uint64_t offset; };
    std::vector<Entry> entries;
    for (uint64_t i = 0; i < n_tensors; i++) {
        Entry e{r.text(), {F32, 1, 1, nullptr}, 0};
        const auto dims = r.get<uint32_t>();
        if (dims < 1 || dims > 2) throw std::runtime_error("unexpected shape of " + e.name);
        e.t.cols = r.get<int64_t>();
        if (dims == 2) e.t.rows = r.get<int64_t>();
        e.t.type = (Type)r.get<uint32_t>();
        e.offset = r.get<uint64_t>();
        if (e.t.type != F32 && e.t.type != Q4_K && e.t.type != Q6_K) throw std::runtime_error(e.name + " is stored in a way this engine cannot read (it reads F32, Q4_K and Q6_K)");
        if (e.t.type != F32 && e.t.cols % 256) throw std::runtime_error("unexpected shape of " + e.name);
        entries.push_back(e);
    }
    const uint64_t align = numbers.count("general.alignment") ? (uint64_t)numbers["general.alignment"] : 32;
    const uint64_t start = ((r.at - file_) + align - 1) / align * align;
    for (auto &e : entries) {
        const uint64_t bytes = e.t.row_bytes() * e.t.rows;
        if (e.t.rows < 1 || e.t.cols < 1 || start + e.offset > size_ || bytes > size_ - start - e.offset) throw std::runtime_error("the model file is cut short at " + e.name);
        e.t.data = file_ + start + e.offset;
        tensors_[e.name] = e.t;
    }

    auto &t = tokenizer;
    if (t.kinds_.size() != t.pieces_.size() || t.pieces_.empty()) throw std::runtime_error("the model file has no usable tokenizer");
    for (int i = 0; i < t.size(); i++) {
        t.ids_[t.pieces_[i]] = i;
        if (t.kinds_[i] == 3 || t.kinds_[i] == 4) t.special_.push_back({t.pieces_[i], i});
    }
    std::sort(t.special_.begin(), t.special_.end(), [](auto &a, auto &b) { return a.first.size() > b.first.size(); });
    for (size_t i = 0; i < merges.size(); i++) {
        const size_t gap = merges[i].find(' ', 1);
        const int a = t.find(merges[i].substr(0, gap)), b = t.find(merges[i].substr(gap + 1)), both = t.find(merges[i].substr(0, gap) + merges[i].substr(gap + 1));
        if (a < 0 || b < 0 || both < 0) continue;
        const uint64_t pair = (uint64_t)a << 32 | (uint32_t)b;
        t.ranks_.emplace(pair, (int)i);
        t.merged_.emplace(pair, both);
    }
}

Tensor Model::tensor(const std::string &name) const {
    auto found = tensors_.find(name);
    if (found == tensors_.end()) throw std::runtime_error("the model file has no " + name);
    return found->second;
}

Model::Model(const std::string &path, int context, int threads) : context(context), pool_(threads) {
    const int fd = open(path.c_str(), O_RDONLY | O_CLOEXEC);
    struct stat st;
    if (fd < 0 || fstat(fd, &st)) throw std::runtime_error("cannot open " + path);
    size_ = st.st_size;
    // Mapped, not read: starting is instant, and the weights are shared with every other program that uses the file.
    void *map = mmap(nullptr, size_, PROT_READ, MAP_SHARED, fd, 0);
    close(fd);
    if (map == MAP_FAILED) throw std::runtime_error("cannot map " + path);
    file_ = (const uint8_t *)map;
    parse();
    embedding_ = tensor("token_embd.weight");
    output_ = tensors_.count("output.weight") ? tensor("output.weight") : embedding_;  // small models use one table for both
    output_norm_ = tensor("output_norm.weight");
    for (int i = 0; i < layers_; i++) {
        const std::string b = "blk." + std::to_string(i) + ".";
        blocks_.push_back({tensor(b + "attn_norm.weight"), tensor(b + "attn_q.weight"), tensor(b + "attn_k.weight"), tensor(b + "attn_v.weight"), tensor(b + "attn_output.weight"),
                           tensor(b + "attn_q_norm.weight"), tensor(b + "attn_k_norm.weight"), tensor(b + "ffn_norm.weight"), tensor(b + "ffn_gate.weight"), tensor(b + "ffn_up.weight"), tensor(b + "ffn_down.weight")});
    }
    const size_t cache = (size_t)layers_ * context * kv_heads_ * head_dim_;
    keys_.resize(cache);
    values_.resize(cache);
    cos_.resize((size_t)context * head_dim_ / 2);
    sin_.resize(cos_.size());
    for (int p = 0; p < context; p++)
        for (int i = 0; i < head_dim_ / 2; i++) {
            const double angle = p * std::pow((double)rope_base_, -2.0 * i / head_dim_);
            cos_[(size_t)p * head_dim_ / 2 + i] = (float)std::cos(angle);
            sin_[(size_t)p * head_dim_ / 2 + i] = (float)std::sin(angle);
        }
    logits_.resize(vocab_);
}

Model::~Model() { if (file_) munmap((void *)file_, size_); }

// ---------- the network ----------

void Model::multiply(const Tensor &m, const float *in, float *out, int n) {
    const double start = now();
    if (exact) {
        pool_.split(m.rows, [&](int64_t a, int64_t b) {
            std::vector<float> row(m.cols);
            for (int64_t r = a; r < b; r++) {
                unpack_row(m, r, row.data());
                for (int i = 0; i < n; i++) {
                    double total = 0;
                    for (int64_t c = 0; c < m.cols; c++) total += (double)row[c] * in[i * m.cols + c];
                    out[i * m.rows + r] = (float)total;
                }
            }
        });
        timing.matrix += now() - start;
        return;
    }
    const int64_t blocks = m.cols / 256;
    scratch_.resize(sizeof(BlockQ8) * blocks * n);
    auto *q8 = (BlockQ8 *)scratch_.data();
    pool_.split(n, [&](int64_t a, int64_t b) { for (int64_t i = a; i < b; i++) to_q8(in + i * m.cols, q8 + i * blocks, m.cols); }, 1);
    // One row of the matrix against all n vectors before the next row: the row is then already in the cache.
    pool_.split(m.rows, [&](int64_t a, int64_t b) {
        for (int64_t r = a; r < b; r++)
            for (int i = 0; i < n; i++) out[i * m.rows + r] = (m.type == Q4_K ? dot_q4 : dot_q6)(m.row(r), q8 + i * blocks, m.cols);
    }, 32);
    timing.matrix += now() - start;
}

void Model::attention(const Layer &l, int layer, float *x, int n, int past) {
    const int hd = head_dim_, kv = kv_heads_ * hd, shared = heads_ / kv_heads_;
    std::vector<float> in(x, x + (size_t)n * dim_), q((size_t)n * heads_ * hd), k((size_t)n * kv), v((size_t)n * kv), mixed((size_t)n * heads_ * hd), out((size_t)n * dim_);
    for (int i = 0; i < n; i++) rms_norm(&in[(size_t)i * dim_], (const float *)l.attn_norm.data, dim_, eps_);
    multiply(l.q, in.data(), q.data(), n);
    multiply(l.k, in.data(), k.data(), n);
    multiply(l.v, in.data(), v.data(), n);

    const double start = now();
    uint16_t *keys = &keys_[(size_t)layer * context * kv], *values = &values_[(size_t)layer * context * kv];
    // Positions are put in by turning pairs of numbers through an angle that grows with the position (RoPE).
    auto prepare = [&](float *head, const Tensor &norm, int position) {
        rms_norm(head, (const float *)norm.data, hd, eps_);
        const float *c = &cos_[(size_t)position * hd / 2], *s = &sin_[(size_t)position * hd / 2];
        for (int j = 0; j < hd / 2; j++) {
            const float a = head[j], b = head[j + hd / 2];
            head[j] = a * c[j] - b * s[j];
            head[j + hd / 2] = a * s[j] + b * c[j];
        }
    };
    for (int i = 0; i < n; i++) {
        for (int h = 0; h < heads_; h++) prepare(&q[(size_t)(i * heads_ + h) * hd], l.q_norm, past + i);
        for (int h = 0; h < kv_heads_; h++) prepare(&k[(size_t)(i * kv_heads_ + h) * hd], l.k_norm, past + i);
        to_half(&k[(size_t)i * kv], keys + (size_t)(past + i) * kv, kv);
        to_half(&v[(size_t)i * kv], values + (size_t)(past + i) * kv, kv);
    }
    // Every head looks back at all earlier positions. Those were computed once and kept: that is the KV cache.
    pool_.split((int64_t)n * heads_, [&](int64_t a, int64_t b) {
        std::vector<float> weights(past + n);
        for (int64_t job = a; job < b; job++) {
            const int i = (int)(job / heads_), h = (int)(job % heads_), g = h / shared, seen = past + i + 1;
            const float *query = &q[(size_t)job * hd];
            for (int p = 0; p < seen; p++) weights[p] = dot_half(query, keys + (size_t)p * kv + g * hd, hd) / std::sqrt((float)hd);
            softmax(weights.data(), seen);
            float *to = &mixed[(size_t)job * hd];
            std::fill(to, to + hd, 0.f);
            for (int p = 0; p < seen; p++) add_scaled_half(to, values + (size_t)p * kv + g * hd, weights[p], hd);
        }
    }, 2);
    timing.attention += now() - start;
    multiply(l.o, mixed.data(), out.data(), n);
    for (size_t i = 0; i < out.size(); i++) x[i] += out[i];
}

void Model::feed_forward(const Layer &l, float *x, int n) {
    std::vector<float> in(x, x + (size_t)n * dim_), gate((size_t)n * hidden_), up((size_t)n * hidden_), out((size_t)n * dim_);
    for (int i = 0; i < n; i++) rms_norm(&in[(size_t)i * dim_], (const float *)l.ffn_norm.data, dim_, eps_);
    multiply(l.gate, in.data(), gate.data(), n);
    multiply(l.up, in.data(), up.data(), n);
    const double start = now();
    pool_.split(n, [&](int64_t a, int64_t b) { for (int64_t i = a; i < b; i++) silu_times(&gate[i * hidden_], &up[i * hidden_], hidden_); }, 1);
    timing.other += now() - start;
    multiply(l.down, gate.data(), out.data(), n);
    for (size_t i = 0; i < out.size(); i++) x[i] += out[i];
}

const std::vector<float> &Model::forward(const int *tokens, int n, int past) {
    if (n < 1 || past < 0 || past + n > context) throw std::runtime_error("the text is longer than the context");
    std::vector<float> x;
    for (int done = 0; done < n;) {  // a long prompt goes in pieces, to keep the working memory small
        const int now_n = std::min(n - done, 64);
        x.resize((size_t)now_n * dim_);
        for (int i = 0; i < now_n; i++) {
            const int token = tokens[done + i];
            if (token < 0 || token >= vocab_) throw std::runtime_error("there is no such token");
            unpack_row(embedding_, token, &x[(size_t)i * dim_]);
        }
        for (int l = 0; l < layers_; l++) {
            attention(blocks_[l], l, x.data(), now_n, past + done);
            feed_forward(blocks_[l], x.data(), now_n);
        }
        done += now_n;
        if (done == n) {
            float *last = &x[(size_t)(now_n - 1) * dim_];
            rms_norm(last, (const float *)output_norm_.data, dim_, eps_);
            multiply(output_, last, logits_.data(), 1);
        }
    }
    return logits_;
}

// A Qwen3 language model, from a GGUF file to the next token, with nothing but the C++ standard library.
#pragma once
#include <cstdint>
#include <functional>
#include <memory>
#include <string>
#include <string_view>
#include <unordered_map>
#include <vector>

enum Type : uint32_t { F32 = 0, Q4_K = 12, Q6_K = 14 };

struct Tensor {  // a matrix of `rows` rows, each `cols` long, as it lies in the file
    Type type;
    int64_t cols, rows;
    const uint8_t *data;
    size_t row_bytes() const;
    const uint8_t *row(int64_t r) const { return data + r * row_bytes(); }
};

class Threads {  // workers that stay awake between jobs: a token needs about 400 jobs, too many to start threads for
public:
    explicit Threads(int n);
    ~Threads();
    int count() const { return n_; }
    void run(const std::function<void(int)> &job);  // calls job(0..n-1), each on its own thread
    void split(int64_t total, const std::function<void(int64_t, int64_t)> &job, int64_t grain = 16);  // work is handed out in small pieces
private:
    struct State;
    std::unique_ptr<State> s_;
    int n_;
};

class Tokenizer {
public:
    std::vector<int> encode(std::string_view text, bool special = true) const;
    std::string decode(int token) const;
    int find(const std::string &piece) const;
    int size() const { return (int)pieces_.size(); }
    bool is_control(int token) const { return kinds_[token] == 3; }
private:
    friend class Model;
    void split_words(std::string_view text, std::vector<int> &out) const;
    void merge(const std::string &word, std::vector<int> &out) const;
    std::vector<std::string> pieces_;
    std::vector<int> kinds_;
    std::unordered_map<std::string, int> ids_;
    std::unordered_map<uint64_t, int> ranks_;  // (left id, right id) -> which pair is merged first
    std::unordered_map<uint64_t, int> merged_;
    std::vector<std::pair<std::string, int>> special_;
};

struct Timing { double matrix = 0, attention = 0, other = 0; };  // seconds, to see where the time goes

class Model {
public:
    Model(const std::string &path, int context, int threads);
    ~Model();
    // Reads tokens at positions `past`, `past`+1, ... and returns the scores for what comes after the last one.
    const std::vector<float> &forward(const int *tokens, int n, int past);
    Tokenizer tokenizer;
    int context, end_token;
    std::string name;
    Timing timing;
    bool exact = false;  // skip the rounding of vectors to 8 bits: slow, and the yardstick for the fast way
private:
    struct Layer { Tensor attn_norm, q, k, v, o, q_norm, k_norm, ffn_norm, gate, up, down; };
    void parse();
    Tensor tensor(const std::string &name) const;
    void multiply(const Tensor &m, const float *in, float *out, int n);  // out[i] = m * in[i], for n vectors
    void attention(const Layer &l, int layer, float *x, int n, int past);
    void feed_forward(const Layer &l, float *x, int n);
    const uint8_t *file_ = nullptr;
    size_t size_ = 0;
    std::unordered_map<std::string, Tensor> tensors_;
    int dim_, layers_, heads_, kv_heads_, head_dim_, hidden_, vocab_;
    float eps_, rope_base_;
    Tensor embedding_, output_, output_norm_;
    std::vector<Layer> blocks_;
    std::vector<uint16_t> keys_, values_;  // the KV cache, in half precision: [layer][position][kv_heads * head_dim]
    std::vector<float> cos_, sin_, logits_;
    std::vector<uint8_t> scratch_;
    Threads pool_;
};

// kernels.cpp
struct BlockQ8 { float scale; int8_t q[256]; int16_t sums[16]; };  // 256 numbers as whole numbers, with sums of 16
void to_q8(const float *x, BlockQ8 *out, int64_t n);
void unpack_row(const Tensor &t, int64_t row, float *out);
float dot_q4(const uint8_t *row, const BlockQ8 *y, int64_t n);
float dot_q6(const uint8_t *row, const BlockQ8 *y, int64_t n);
float dot_q4_plain(const uint8_t *row, const BlockQ8 *y, int64_t n);  // the same maths, one number at a time: to test the fast ones
float dot_q6_plain(const uint8_t *row, const BlockQ8 *y, int64_t n);
float dot_half(const float *a, const uint16_t *b, int n);
void add_scaled_half(float *out, const uint16_t *x, float by, int n);
void to_half(const float *x, uint16_t *out, int n);
void rms_norm(float *x, const float *weight, int n, float eps);
void softmax(float *x, int n);
void silu_times(float *x, const float *by, int n);

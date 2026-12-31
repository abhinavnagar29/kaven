// travo-lm: run a Qwen3 model on the processor.
//   travo-lm MODEL.gguf generate "text" [-n 64] [-t threads] [-c context]   continue a text, always taking the likeliest token
//   travo-lm MODEL.gguf tokens < file                                       token numbers of the text
//   travo-lm MODEL.gguf scores "text"                                       the ten likeliest next tokens, with their scores
//   travo-lm MODEL.gguf bench                                               speed, and where the time goes
//   travo-lm MODEL.gguf selftest                                            the fast loops against the plain ones
#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <iostream>
#include <iterator>
#include <random>
#include <thread>

#include "model.h"

static double now() { return std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count(); }

static int selftest() {
    std::mt19937 rng(1);
    std::normal_distribution<float> normal;
    double worst = 0;
    for (int round = 0; round < 2000; round++) {
        const int blocks = 1 + rng() % 8, n = blocks * 256;
        std::vector<float> y(n);
        const float spread = std::exp(normal(rng) * 3);
        for (float &v : y) v = round % 50 == 0 ? 0 : normal(rng) * spread;
        std::vector<BlockQ8> q(blocks);
        to_q8(y.data(), q.data(), n);
        for (int kind = 0; kind < 2; kind++) {
            const int size = kind ? 210 : 144;
            std::vector<uint8_t> row(blocks * size);
            for (auto &b : row) b = rng();
            for (int b = 0; b < blocks; b++) {  // the scale fields must be ordinary numbers, not infinities
                const uint16_t one = 0x3c00 + rng() % 64;
                if (kind) std::memcpy(&row[b * size + 208], &one, 2);
                else { std::memcpy(&row[b * size], &one, 2); std::memcpy(&row[b * size + 2], &one, 2); }
            }
            const float fast = (kind ? dot_q6 : dot_q4)(row.data(), q.data(), n), plain = (kind ? dot_q6_plain : dot_q4_plain)(row.data(), q.data(), n);
            double size_of = 1e-9;
            for (float v : y) size_of += std::fabs(v) * 63 * (kind ? 32 : 16);
            worst = std::max(worst, std::fabs(fast - plain) / size_of);
        }
    }
    std::printf("fast and plain loops differ by at most %.2g of the size of the numbers\n", worst);
    return worst < 1e-5 ? 0 : 1;
}

int main(int argc, char **argv) try {
    if (argc < 3) { std::fputs("usage: travo-lm MODEL.gguf generate|tokens|scores|bench|selftest [text] [-n N] [-t THREADS] [-c CONTEXT]\n", stderr); return 2; }
    const std::string mode = argv[2];
    std::string text;
    int n = 64, context = 2048, threads = std::max(1u, std::thread::hardware_concurrency() / 2);  // one for each real core
    for (int i = 3; i < argc; i++) {
        if (!std::strcmp(argv[i], "-n") && i + 1 < argc) n = std::atoi(argv[++i]);
        else if (!std::strcmp(argv[i], "-t") && i + 1 < argc) threads = std::atoi(argv[++i]);
        else if (!std::strcmp(argv[i], "-c") && i + 1 < argc) context = std::atoi(argv[++i]);
        else text = argv[i];
    }
    if (mode == "selftest") return selftest();
    Model model(argv[1], mode == "tokens" ? 1 : context, threads);
    if (mode == "tokens") {
        std::string all((std::istreambuf_iterator<char>(std::cin)), {});
        for (int t : model.tokenizer.encode(all)) std::printf("%d ", t);
        std::puts("");
        return 0;
    }
    if (mode == "bench") text = "The history of computing is the history of people finding better ways to give work to machines. ";
    if (mode == "bench") while (text.size() < 1500) text += text;
    std::vector<int> tokens = model.tokenizer.encode(text);
    if (tokens.empty()) { std::fputs("no text\n", stderr); return 2; }
    if (mode == "bench") tokens.resize(std::min<size_t>(tokens.size(), 256));
    model.exact = std::getenv("TRAVO_LM_EXACT") != nullptr;
    const double start = now();
    const std::vector<float> *scores = &model.forward(tokens.data(), (int)tokens.size(), 0);
    const double read = now() - start;
    if (mode == "scores") {
        std::vector<int> order(scores->size());
        for (size_t i = 0; i < order.size(); i++) order[i] = (int)i;
        std::partial_sort(order.begin(), order.begin() + 10, order.end(), [&](int a, int b) { return (*scores)[a] > (*scores)[b]; });
        for (int i = 0; i < 10; i++) std::printf("%d\t%.4f\t%s\n", order[i], (*scores)[order[i]], model.tokenizer.decode(order[i]).c_str());
        return 0;
    }
    const Timing reading = model.timing;
    int made = 0, past = (int)tokens.size();
    double write = now();
    for (; made < n && past < context; made++) {
        int next = (int)(std::max_element(scores->begin(), scores->end()) - scores->begin());
        if (next == model.end_token && mode != "bench") break;
        if (mode == "generate") { std::fputs(model.tokenizer.decode(next).c_str(), stdout); std::fflush(stdout); }
        scores = &model.forward(&next, 1, past++);
    }
    write = now() - write;
    if (mode == "generate") std::puts("");
    std::fprintf(stderr, "%s, %d threads: read %zu tokens at %.1f a second, wrote %d at %.1f a second\n", model.name.c_str(), threads, tokens.size(), tokens.size() / read, made, made / write);
    if (mode == "bench") {
        const double m = model.timing.matrix - reading.matrix, a = model.timing.attention - reading.attention, o = model.timing.other - reading.other;
        std::fprintf(stderr, "writing: %.0f%% matrix products, %.0f%% attention, %.0f%% activation, %.0f%% the rest\n", 100 * m / write, 100 * a / write, 100 * o / write, 100 * (write - m - a - o) / write);
    }
    return 0;
} catch (const std::exception &e) {
    std::fprintf(stderr, "travo-lm: %s\n", e.what());
    return 1;
}

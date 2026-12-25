#include "models.hpp"

namespace bathsim {

// A new model needs a file in models/, a line here and a line in the list below.
ModelInfo empirical_fopdt();
ModelInfo empirical_sopdt();
ModelInfo theoretical_1node();
ModelInfo theoretical_3node();
ModelInfo theoretical_4node();

const std::vector<ModelInfo>& models() {
    static const std::vector<ModelInfo> all = {
        empirical_fopdt(),   empirical_sopdt(),   theoretical_1node(),
        theoretical_3node(), theoretical_4node(),
    };
    return all;
}

std::unique_ptr<Model> make_model(const std::string& name, const ParamMap& params) {
    return make_block(find_block(models(), name, "model"), params);
}

}  // namespace bathsim

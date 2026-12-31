# Training a model of your own with ELI

How to fine-tune a model on your own conversations with ELI, on your own computer, and chat with the result. The
stages, files and safety rules behind it are in [lora_pipeline.md](lora_pipeline.md).

## What it is for

- **The manner, not the facts.** Training teaches a model how to answer. What ELI knows about you, its persona and its
  memories are given to the model fresh in every turn, and stay out of the training: frozen into a model they would go
  out of date.
- **An adapter, not a new model.** ELI trains a LoRA adapter: small matrices beside a base model that stays as it is.
  That fits one ordinary graphics card. Training a model from nothing does not, and is not offered.
- **Few good examples beat many poor ones.** The model imitates whatever it is given, mistakes included.

## What you need

| | |
|---|---|
| Graphics card | NVIDIA, or AMD on Linux with PyTorch's ROCm build. Apple and Intel graphics are recognised but cannot train; on the processor a run takes days, and ELI says so |
| Memory on the card | Roughly the size of the base model's files plus 2 GB. In 4 bits (NVIDIA with `bitsandbytes`): about a third of the files' size plus 2 GB. ELI works out the figure for your model and settings |
| Software | ELI from source, with `pip install -e ".[training]"` in its environment. The finished apps do not carry it |
| Base model | A **Hugging Face model folder** (`config.json`, `.safetensors`, a tokeniser). A `.gguf` cannot be trained |

Choose a base that reads at least 16,000 tokens at once: ELI's own prompt takes several thousand of them. Its licence
decides what you may do with the result. To fetch one (this goes online):

```bash
.venv/bin/hf download <publisher>/<model> --local-dir models/hf/<model>
```

## The four steps: Labs ▸ 🎓 Training

**1. Hardware.** Which card and maker, its free memory, whether 4 bits are possible, which packages are missing, and
every Hugging Face model folder found, with its family and size.

**2. Target.** Name what you are training and pick its base folder. The family is read from the folder's own
`config.json`. Two targets for Phi-3 come built in.

**3. Data.** ELI collects candidates from your stored conversations and your corrections, leaves out
exchanges that hold a key or a password, writes your home folder's name out of the rest, rejects what is plainly broken
and marks what needs a look. You approve, edit or reject; "Approve all clean rows"
takes the unmarked ones together. **Nothing is trained that you did not approve.** Take out every answer that was
wrong, invented or not in the manner you want. Editing an answer to what it should have been is the best example there
is.

**4. Train.** Pick a recipe, or set the numbers under Advanced:

| Recipe | Steps | Longest example | Examples per step | Learning rate |
|---|---|---|---|---|
| Light | 60 | 256 tokens | 4 | 0.0002 |
| Standard | 300 | 512 tokens | 8 | 0.0001 |
| Deep | 1,200 | 1,024 tokens | 16 | 0.00005 |

"Check readiness" makes every check and trains nothing. "Start training" shows each step and its loss, and Cancel stops
after the step it is on. The adapter you had is never overwritten.

**Reading the loss.** It should fall and then level out. Falling towards nothing means the model is learning your
examples by heart: use fewer steps. Not falling at all means too few examples, or too low a learning rate.

"Train a lora overnight" does the same at night, for the target you name, else the first one that is ready.

## From the adapter to a model ELI can load

ELI does not do this step: the model it answers with has not changed until you have. It needs llama.cpp's own tools
(`git clone https://github.com/ggml-org/llama.cpp`, its Python requirements installed, and `llama-quantize` built).

1. Put the adapter into the base model. Save as `merge.py` and run it with ELI's Python:

   ```python
   import sys
   from peft import PeftModel
   from transformers import AutoModelForCausalLM, AutoTokenizer

   base, adapter, out = sys.argv[1:4]
   model = AutoModelForCausalLM.from_pretrained(base, torch_dtype="auto")
   PeftModel.from_pretrained(model, adapter).merge_and_unload().save_pretrained(out)
   AutoTokenizer.from_pretrained(base).save_pretrained(out)
   ```

   ```bash
   .venv/bin/python merge.py <base folder> <adapter folder> merged
   ```

2. Turn it into a GGUF and make it smaller:

   ```bash
   python llama.cpp/convert_hf_to_gguf.py merged --outtype f16 --outfile my-model-f16.gguf
   llama.cpp/build/bin/llama-quantize my-model-f16.gguf models/chat/my-model-Q4_K_M.gguf Q4_K_M
   ```

3. Choose it in **Settings → Models**. How much it reads at once and where it runs are worked out from the file.

## Is it better?

A low loss says nothing about that. Ask the base model and yours the same questions, and look for four things:

1. It answers in the manner you trained.
2. It still says so when it cannot do something, and invents no result.
3. It still takes up what you tell it now. If it only repeats your examples, train less.
4. It is no worse at sums, code and reasoning than its base.

Keep the questions, and ask them again after every run.

## When something stops it

| What you see | What to do |
|---|---|
| "dataset has no usable rows" | Nothing is approved yet: step 3 |
| "base model is GGUF" | Choose a Hugging Face model folder |
| "base_family mismatch" | The target was declared for another kind of model: declare it again on this folder |
| It needs more memory than is free | Close other programs that use the card, take shorter examples, install `bitsandbytes`, or take a smaller base |
| The trained model writes nonsense | The base reads too few tokens at once, or the conversion failed: try the base converted the same way |
| It invents actions or results | It was trained on answers that did: take them out and train again |

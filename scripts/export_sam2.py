"""Export Meta's SAM 2.1 Hiera Tiny for a single box. See docs/MODELS.md."""

import argparse
import hashlib
from pathlib import Path

import numpy as np
import onnx
import onnxruntime as ort
import torch
from onnxsim import simplify
from sam2.build_sam import build_sam2
from sam2.sam2_image_predictor import SAM2ImagePredictor

CHECKPOINT_SHA256 = "7402e0d864fa82708a20fbd15bc84245c2f26dff0eb43a4b5b93452deb34be69"
FEATURES = ["high0", "high1", "embedding"]


class Encoder(torch.nn.Module):
    def __init__(self, model):
        super().__init__()
        self.model = model

    def forward(self, image):
        high0, high1, low = self.model.forward_image(image)["backbone_fpn"]
        return high0, high1, low + self.model.no_mem_embed.reshape(1, -1, 1, 1)


class Decoder(torch.nn.Module):
    def __init__(self, model):
        super().__init__()
        self.prompts = model.sam_prompt_encoder
        self.decoder = model.sam_mask_decoder

    def forward(self, high0, high1, embedding, box):
        labels = torch.tensor([[2, 3]], dtype=torch.int32)
        sparse, dense = self.prompts(points=(box, labels), boxes=None, masks=None)
        masks, scores, _, _ = self.decoder(
            image_embeddings=embedding,
            image_pe=self.prompts.get_dense_pe(),
            sparse_prompt_embeddings=sparse,
            dense_prompt_embeddings=dense,
            multimask_output=False,
            repeat_image=False,
            high_res_features=[high0, high1],
        )
        return torch.nn.functional.interpolate(masks, size=(1024, 1024), mode="bilinear", align_corners=False), scores


def export(module, inputs, path, names, outputs):
    torch.onnx.export(
        module.eval(), inputs, str(path), input_names=names, output_names=outputs, opset_version=17, dynamo=False
    )
    # Fold the fixed window shapes before shipping. ORT Web rejects a transient
    # shape inferred by the raw Torch export that desktop ORT silently corrects.
    graph, valid = simplify(str(path))
    if not valid:
        raise RuntimeError(f"Unable to simplify {path}")
    onnx.save(graph, str(path))
    onnx.checker.check_model(str(path), full_check=True)
    return ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])


@torch.no_grad()
def main(checkpoint, output):
    with checkpoint.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if digest != CHECKPOINT_SHA256:
        raise ValueError("Unexpected checkpoint. Use Meta's sam2.1_hiera_tiny.pt.")
    output.mkdir(parents=True, exist_ok=True)
    model = build_sam2("configs/sam2.1/sam2.1_hiera_t.yaml", str(checkpoint), device="cpu")
    predictor = SAM2ImagePredictor(model)
    image = np.full((300, 500, 3), 220, dtype=np.uint8)
    image[90:180, 110:390] = (30, 60, 110)
    box = np.array([100, 85, 400, 185], dtype=np.float32)
    predictor.set_image(image)
    _, _, reference = predictor.predict(box=box, multimask_output=False)
    expected = predictor._transforms.postprocess_masks(torch.from_numpy(reference[None]), (1024, 1024)).numpy()[0] > 0
    tensor = predictor._transforms(image).unsqueeze(0)
    prompt = predictor._transforms.transform_boxes(torch.tensor(box), True, image.shape[:2])
    encoder = Encoder(model)
    features = encoder(tensor)
    enc = export(encoder, (tensor,), output / "sam2.1_t_encoder.onnx", ["image"], FEATURES)
    dec = export(
        Decoder(model), (*features, prompt), output / "sam2.1_t_decoder.onnx", [*FEATURES, "box"], ["masks", "scores"]
    )
    actual = dict(zip(FEATURES, enc.run(None, {"image": tensor.numpy()}), strict=True))
    masks, _ = dec.run(None, {**actual, "box": prompt.numpy()})
    got = masks[0] > 0
    iou = np.logical_and(got, expected).sum() / np.logical_or(got, expected).sum()
    print(f"Mask IoU vs Meta predictor: {iou:.6f}")
    if not iou >= 0.99:
        raise RuntimeError("The exported masks differ from the reference")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkpoint", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    main(args.checkpoint, args.output)

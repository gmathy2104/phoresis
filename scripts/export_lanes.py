"""Adapt the original lane model for ONNX Runtime Web. See docs/MODELS.md."""

import argparse
import hashlib
from pathlib import Path

import onnx
from onnx import TensorProto, helper, numpy_helper

SOURCE_SHA256 = "be9af02e19b37a5a1835a67e2c79bd0ea9c24ffa225dff4f57011768336c6075"


def ordered_nodes(graph):
    """The original exporter put the input cast after the convolution that uses it."""
    ready = {item.name for item in [*graph.input, *graph.initializer]} | {""}
    pending = list(graph.node)
    while pending:
        remaining = []
        for node in pending:
            if ready.issuperset(node.input):
                yield node
                ready.update(node.output)
            else:
                remaining.append(node)
        if len(remaining) == len(pending):
            raise ValueError("Missing or cyclic ONNX inputs")
        pending = remaining


def export(source, output):
    if hashlib.sha256(source.read_bytes()).hexdigest() != SOURCE_SHA256:
        raise ValueError("Expected the original FP16 lane model. See docs/MODELS.md.")
    if source.resolve() == output.resolve():
        raise ValueError("Use a separate output file")
    model = onnx.load(source)
    graph = model.graph
    nodes = list(ordered_nodes(graph))

    # Keep weights compact in transit. Compute in float32 even on GPUs with shader-f16.
    casts = []
    for weight in graph.initializer:
        if weight.data_type == TensorProto.FLOAT16:
            name = weight.name
            weight.name = f"{name}__fp16"
            casts.append(helper.make_node("Cast", [weight.name], [name], to=TensorProto.FLOAT))

    for node in nodes:
        for attr in node.attribute:
            if node.op_type == "Cast" and attr.name == "to" and attr.i == TensorProto.FLOAT16:
                attr.i = TensorProto.FLOAT
            if attr.HasField("t") and attr.t.data_type == TensorProto.FLOAT16:
                attr.t.CopyFrom(numpy_helper.from_array(numpy_helper.to_array(attr.t).astype("float32")))
    for item in graph.value_info:
        if item.type.tensor_type.elem_type == TensorProto.FLOAT16:
            item.type.tensor_type.elem_type = TensorProto.FLOAT

    del graph.node[:]
    graph.node.extend(casts + nodes)
    # Convert operator semantics, not just the version field.
    model = onnx.version_converter.convert_version(model, 19)
    onnx.checker.check_model(model, full_check=True)
    onnx.save(model, output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    export(args.source, args.output)

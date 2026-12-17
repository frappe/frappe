import { createApp, watch, computed, h, ref, onMounted, onUnmounted } from "vue";
import Cropper from "cropperjs";
import { createPopper } from "@popperjs/core";
import installFileUploader from "./mount.js";

installFileUploader(
	{ createApp, watch, computed, h, ref, onMounted, onUnmounted },
	Cropper,
	createPopper
);

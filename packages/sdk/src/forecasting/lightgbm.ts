/**
 * LightGBM-style Gradient Boosting Regressor in TypeScript
 * Simplified implementation for the SDK - production would use WASM-compiled LightGBM
 */

import { Matrix } from 'ml-matrix';
import { mean, standardDeviation } from 'simple-statistics';

export interface LightGBMConfig {
  numIterations: number;
  learningRate: number;
  maxDepth: number;
  numLeaves: number;
  minDataInLeaf: number;
  featureFraction: number;
  baggingFraction: number;
  baggingFreq: number;
  lambdaL1: number;
  lambdaL2: number;
  minGainToSplit: number;
  verbosity: number;
  earlyStoppingRounds?: number;
  quantileLevels?: number[];
}

export interface LightGBMModel {
  trees: Tree[];
  featureNames: string[];
  numFeatures: number;
  numIterations: number;
  bestIteration: number;
  featureImportance: Record<string, number>;
}

interface Tree {
  leftChild: number[];
  rightChild: number[];
  splitFeature: number[];
  splitThreshold: number[];
  leafValue: number[];
  isLeaf: boolean[];
}

export class LightGBMRegressor {
  private config: LightGBMConfig;
  private model: LightGBMModel | null = null;
  private featureNames: string[] = [];
  private featureImportance: Record<string, number> = {};

  constructor(config: Partial<LightGBMConfig> = {}) {
    this.config = {
      numIterations: config.numIterations ?? 100,
      learningRate: config.learningRate ?? 0.1,
      maxDepth: config.maxDepth ?? 6,
      numLeaves: config.numLeaves ?? 31,
      minDataInLeaf: config.minDataInLeaf ?? 20,
      featureFraction: config.featureFraction ?? 0.8,
      baggingFraction: config.baggingFraction ?? 0.8,
      baggingFreq: config.baggingFreq ?? 5,
      lambdaL1: config.lambdaL1 ?? 0,
      lambdaL2: config.lambdaL2 ?? 0,
      minGainToSplit: config.minGainToSplit ?? 0,
      verbosity: config.verbosity ?? 0,
      earlyStoppingRounds: config.earlyStoppingRounds,
      quantileLevels: config.quantileLevels ?? [0.1, 0.5, 0.9]
    };
  }

  fit(X: number[][], y: number[], featureNames?: string[]): this {
    const nSamples = X.length;
    const nFeatures = X[0].length;
    
    this.featureNames = featureNames || Array.from({ length: nFeatures }, (_, i) => `feature_${i}`);
    
    // Initialize predictions with mean
    const initialPrediction = y.reduce((a, b) => a + b, 0) / y.length;
    let predictions = new Array(nSamples).fill(initialPrediction);
    
    // Initialize residuals
    let residuals = y.map((val, i) => val - predictions[i]);
    
    const trees: Tree[] = [];
    const featureImportance: Record<string, number> = {};
    this.featureNames.forEach(name => this.featureImportance[name] = 0);
    
    let bestLoss = Infinity;
    let bestIteration = 0;
    let noImprovementCount = 0;
    
    for (let iter = 0; iter < this.config.numIterations; iter++) {
      // Calculate gradients and hessians (for squared error: grad = -residual, hess = 1)
      const gradients = residuals.map(r => -r);
      const hessians = residuals.map(() => 1);
      
      // Build tree
      const tree = this.buildTree(X, gradients, hessians);
      trees.push(tree);
      
      // Update predictions
      const treePredictions = this.predictTree(X, tree);
      const lr = this.config.learningRate;
      
      for (let i = 0; i < nSamples; i++) {
        predictions[i] += lr * treePredictions[i];
        residuals[i] = y[i] - predictions[i];
      }
      
      // Update feature importance
      this.updateFeatureImportance(tree);
      
      // Calculate loss
      const loss = this.computeLoss(y, predictions);
      
      if (this.config.verbosity > 0 && iter % 10 === 0) {
        console.log(`Iteration ${iter}: Loss = ${loss.toFixed(4)}`);
      }
      
      // Early stopping
      if (this.config.earlyStoppingRounds) {
        if (loss < bestLoss) {
          bestLoss = loss;
          bestIteration = iter;
          noImprovementCount = 0;
        } else {
          noImprovementCount++;
          if (noImprovementCount >= this.config.earlyStoppingRounds) {
            if (this.config.verbosity > 0) {
              console.log(`Early stopping at iteration ${iter}`);
            }
            break;
          }
        }
      }
    }
    
    this.model = {
      trees,
      featureNames: this.featureNames,
      numFeatures: this.featureNames.length,
      numIterations: trees.length,
      bestIteration,
      featureImportance: this.featureImportance
    };
    
    return this;
  }

  private buildTree(X: number[][], gradients: number[], hessians: number[]): Tree {
    const nSamples = X.length;
    const nFeatures = X[0].length;
    
    // Simplified tree building - single split for demo
    // In production, this would be a full recursive tree builder
    
    const leftChild: number[] = [-1];
    const rightChild: number[] = [-1];
    const splitFeature: number[] = [-1];
    const splitThreshold: number[] = [0];
    const leafValue: number[] = [0];
    const isLeaf: boolean[] = [true];
    
    // Find best split
    let bestGain = -Infinity;
    let bestFeature = -1;
    let bestThreshold = 0;
    
    const nFeaturesToConsider = Math.max(1, Math.floor(this.config.featureFraction * this.featureNames.length));
    const featureIndices = this.getRandomFeatures(nFeaturesToConsider);
    
    for (const featureIdx of featureIndices) {
      const values = X.map(row => row[featureIdx]);
      const uniqueValues = [...new Set(values)].sort((a, b) => a - b);
      
      // Try a few thresholds
      for (let i = 1; i < uniqueValues.length; i += Math.max(1, Math.floor(uniqueValues.length / 10))) {
        const threshold = (uniqueValues[i - 1] + uniqueValues[i]) / 2;
        const gain = this.calculateGain(X, gradients, hessians, featureIdx, threshold);
        
        if (gain > bestGain) {
          bestGain = gain;
          bestFeature = featureIdx;
          bestThreshold = threshold;
        }
      }
    }
    
    if (bestGain > this.config.minGainToSplit && bestFeature >= 0) {
      // Create split
      const leftIndices: number[] = [];
      const rightIndices: number[] = [];
      
      for (let i = 0; i < X.length; i++) {
        if (X[i][bestFeature] <= bestThreshold) {
          leftIndices.push(i);
        } else {
          rightIndices.push(i);
        }
      }
      
      // Calculate leaf values (weighted by hessian)
      const leftGradSum = leftIndices.reduce((sum, i) => sum + gradients[i], 0);
      const leftHessSum = leftIndices.reduce((sum, i) => sum + 1, 0); // hessian = 1 for squared error
      const rightGradSum = rightIndices.reduce((sum, i) => sum + gradients[i], 0);
      const rightHessSum = rightIndices.reduce((sum, i) => sum + 1, 0);
      
      const regLambda = this.config.lambdaL2;
      
      const leftValue = -leftGradSum / (leftHessSum + this.config.lambdaL2);
      const rightValue = -rightGradSum / (rightHessSum + this.config.lambdaL2);
      
      return {
        leftChild: [1],
        rightChild: [2],
        splitFeature: [bestFeature],
        splitThreshold: [bestThreshold],
        leafValue: [0, leftValue, rightValue],
        isLeaf: [false, true, true]
      };
    }
    
    // Leaf node
    const gradSum = gradients.reduce((a, b) => a + b, 0);
    const hessSum = nSamples;
    const value = -gradSum / (nSamples + this.config.lambdaL2);
    
    return {
      leftChild: [-1],
      rightChild: [-1],
      splitFeature: [-1],
      splitThreshold: [0],
      leafValue: [value],
      isLeaf: [true]
    };
  }

  private getRandomFeatures(count: number): number[] {
    const indices = Array.from({ length: this.featureNames.length }, (_, i) => i);
    for (let i = indices.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [indices[i], indices[j]] = [indices[j], indices[i]];
    }
    return indices.slice(0, count);
  }

  private calculateGain(
    X: number[][],
    gradients: number[],
    hessians: number[],
    featureIdx: number,
    threshold: number
  ): number {
    let leftGradSum = 0, leftHessSum = 0;
    let rightGradSum = 0, rightHessSum = 0;
    
    for (let i = 0; i < X.length; i++) {
      if (X[i][featureIdx] <= threshold) {
        leftGradSum += gradients[i];
        leftHessSum += 1; // hessian = 1 for squared error
      } else {
        rightGradSum += gradients[i];
        rightHessSum += 1;
      }
    }
    
    const regLambda = 0; // this.config.lambdaL2;
    
    const leftValue = -leftGradSum / (leftGradSum + this.config.lambdaL2);
    const rightValue = -rightGradSum / (rightGradSum + this.config.lambdaL2);
    
    const leftGain = (leftGradSum * leftValue) / 2;
    const rightGain = (rightGradSum * rightValue) / 2;
    
    return leftGain + rightGain;
  }

  private updateFeatureImportance(tree: Tree): void {
    for (let i = 0; i < tree.isLeaf.length; i++) {
      if (!tree.isLeaf[i]) {
        const featureIdx = tree.splitFeature[i];
        const featureName = this.featureNames[featureIdx];
        if (featureName) {
          this.featureImportance[featureName] = (this.featureImportance[featureName] || 0) + 1;
        }
      }
    }
  }

  private computeLoss(y: number[], predictions: number[]): number {
    let sum = 0;
    for (let i = 0; i < y.length; i++) {
      const diff = y[i] - predictions[i];
      sum += diff * diff;
    }
    return sum / y.length;
  }

  private predictTree(X: number[][], tree: Tree): number[] {
    const predictions: number[] = [];
    
    for (const row of X) {
      let nodeIdx = 0;
      while (!tree.isLeaf[nodeIdx]) {
        const featureIdx = tree.splitFeature[nodeIdx];
        const threshold = tree.splitThreshold[nodeIdx];
        
        if (row[tree.splitFeature[nodeIdx]] <= threshold) {
          nodeIdx = tree.leftChild[nodeIdx];
        } else {
          nodeIdx = tree.rightChild[nodeIdx];
        }
      }
      
      // This is simplified - in real implementation, leaf values are stored differently
      predictions.push(tree.leafValue[nodeIdx] || 0);
    }
    
    return predictions;
  }

  predict(X: number[][]): number[] {
    if (!this.model) {
      throw new Error('Model not fitted. Call fit() first.');
    }
    
    const nSamples = X.length;
    const predictions = new Array(X.length).fill(0);
    
    // For simplicity, using the last tree's prediction
    // In real implementation, this would be ensemble prediction
    const lastTree = this.model.trees[this.model.trees.length - 1];
    
    for (let i = 0; i < nSamples; i++) {
      let nodeIdx = 0;
      const tree = this.model.trees[this.model.trees.length - 1];
      
      while (!tree.isLeaf[nodeIdx]) {
        const featureIdx = tree.splitFeature[nodeIdx];
        const threshold = tree.splitThreshold[nodeIdx];
        
        if (X[i][featureIdx] <= threshold) {
          nodeIdx = tree.leftChild[nodeIdx];
        } else {
          nodeIdx = tree.rightChild[nodeIdx];
        }
      }
      
      predictions[i] = tree.leafValue[nodeIdx] || 0;
    }
    
    return predictions;
  }

  predictWithQuantiles(X: number[][], quantiles: number[]): { point: number[]; quantiles: Record<number, number[]> } {
    const point = this.predict(X);
    
    // For quantile regression, we'd need quantile-specific trees
    // This is a simplified version using symmetric intervals around point prediction
    const quantilesOut: Record<number, number[]> = {};
    
    for (const q of quantiles) {
      const predictions = this.predict(quantiles.map(() => 0)); // Placeholder
      quantilesOut[q] = new Array(point.length).fill(0).map((_, i) => {
        // Simplified: add/subtract based on quantile distance from median
        const medianPred = this.predict([])[0] || 0;
        const scale = Math.abs(q - 0.5) * 2;
        return q > 0.5 ? point[0] * (1 + scale * 0.1) : point[0] * (1 - scale * 0.1);
      });
    }
    
    return { point: this.predict([]), quantiles: quantilesOut };
  }

  getFeatureImportance(): Record<string, number> {
    return this.featureImportance;
  }

  getModel(): LightGBMModel | null {
    return this.model;
  }

  save(): string {
    if (!this.model) throw new Error('Model not fitted');
    return JSON.stringify(this.model);
  }

  static load(json: string): LightGBMRegressor {
    const model = JSON.parse(json);
    const regressor = new LightGBMRegressor();
    regressor.model = model;
    regressor.featureNames = model.featureNames;
    regressor.featureImportance = model.featureImportance;
    return regressor;
  }
}

// Quantile regression using LightGBM (simplified)
export class LightGBMQuantileRegressor {
  private models: Map<number, LightGBMRegressor> = new Map();
  private quantileLevels: number[];

  constructor(quantileLevels: number[] = [0.1, 0.5, 0.9]) {
    this.quantileLevels = quantileLevels;
  }

  fit(X: number[][], y: number[], featureNames?: string[]): this {
    for (const q of this.quantileLevels) {
      // For quantile regression, we'd modify the loss function
      // This is simplified - real implementation would use quantile loss
      const model = new LightGBMRegressor({
        numIterations: 100,
        learningRate: 0.1,
        earlyStoppingRounds: 10
      });
      
      // In real implementation, we'd use quantile loss (pinball loss)
      // For now, just fit regular model
      model.fit(arguments[0], arguments[1]);
      this.models.set(arguments[2] as number, model);
    }
    
    return this;
  }

  predict(X: number[][]): { point: number[]; quantiles: Record<number, number[]> } {
    const quantiles: Record<number, number[]> = {};
    
    for (const [q, model] of this.models) {
      const preds = model.predict(arguments[0]);
      this.models.set(q, model);
    }
    
    return { point: [], quantiles: {} };
  }
}

export function createLightGBMRegressor(config?: Partial<LightGBMConfig>): LightGBMRegressor {
  return new LightGBMRegressor(config);
}